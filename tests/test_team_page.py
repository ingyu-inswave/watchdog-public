"""화면(이슈 #2294 판 C 작업 10, spec 3.8·3.9·3.10) — `/team`, 이슈 목록 머리 한 줄과 「팀」 거르기, 이슈 상세 머리의
「팀 · 담당」/「개인」과 팀 담당 칸, 번호 후보 카드, 새 이슈 판의 「팀」 묶음.

`/team` 은 상태마다(맞음·끊김·막힌 줄·연결 거절·갱신 필요·떠남) 무엇을 하라는지 한 줄을 보이고, 막힌 줄의 「다시 보내기」·
「버리고 서버 것으로 맞추기」와 올리기가 막힌 줄의 「다시 올리기」·「지금 맞추기」가 `POST /team/held` 로 간다. 합류하지 않은
콘솔에는 새 표지가 하나도 없다. 서버는 부르지 않는다(버리기의 다시 받기만 대역으로 바꾼다)."""
import datetime
import json

import pytest

import console
import issues
import jump
import newissue
import team_fixture
import team_page
import teampush
import teamsync
import tracker
from helpers import LiveConsole

NOW = "2026-12-05T10:00:00"
TOKEN = "tok"
BOB, MINE, NOBODY, CAROL = 150, 151, 152, 153     # 팀 이슈 — 담당 bob·alice(나)·없음·carol(꺼짐)


def _today(hm):
    """오늘 그 시각 — 머리 줄은 오늘이면 「HH:MM」만 쓴다. 모듈 상수로 잡으면 수집과 실행 사이에 자정이 지날 때 어긋난다(#20138)."""
    return f"{datetime.date.today().isoformat()}T{hm}:00"


def _x(conn, sql, *args):
    cur = conn.execute(sql, args)
    conn.commit()
    return cur


def _project(conn, key, *, team=1):
    return _x(conn, "INSERT INTO project(key, name, state, brief, created, updated, team)"
                    " VALUES(?, ?, 'active', '', ?, ?, ?)", key, f"{key} 이름", NOW, NOW, team).lastrowid


def _personal(conn, title="개인 일"):
    return tracker.create(conn, title, size="S")


@pytest.fixture
def token(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)


@pytest.fixture
def conn(token):
    c = tracker.connect()
    team_fixture.joined(c)                                       # 나는 alice
    for login, off in (("alice", 0), ("bob", 0), ("carol", 1)):
        c.execute("INSERT INTO team_person(login, disabled, updated) VALUES(?, ?, ?)", (login, off, NOW))
    c.commit()
    for iid, who in ((BOB, "bob"), (MINE, "alice"), (NOBODY, ""), (CAROL, "carol")):
        team_fixture.team_issue(c, iid, title=f"팀 일 {iid}", size="S", assignee=who)
    tracker.setting_set(c, "team.last_pull", _today("14:02"))            # 마지막 맞춤
    tracker.setting_set(c, "team.caught_up", "1")
    yield c
    c.close()


@pytest.fixture
def plain(token):
    """합류하지 않은 콘솔."""
    c = tracker.connect()
    yield c
    c.close()


def _held(conn, iid=BOB, error="rejected: 싫다", entity="log"):
    return _x(conn, "INSERT INTO sync_outbox(at, entity, row_id, issue_id, state, error) VALUES(?, ?, 1, ?, 'held', ?)",
              NOW, entity, iid, error).lastrowid


# ── teamsync.status ───────────────────────────────────────────────────

def test_status_not_joined(plain):
    st = teamsync.status(plain)
    assert st["joined"] is False and st["warn"] is False


def test_status_fields_when_in_step(conn):
    tracker.setting_set(conn, "team.head", "40")
    tracker.setting_set(conn, "team.cursor", "38")
    tracker.setting_set(conn, "team.last_push", _today("14:01"))
    tracker.add_log(conn, BOB, "보낼 줄")                         # 트리거 → 보낼 칸 한 줄
    _x(conn, "INSERT INTO team_pending(issue_id, at, op_id, body, state) VALUES(20001, ?, 'op', '{}', 'wait')", NOW)
    _x(conn, "INSERT INTO team_conflict(kind, key, rule, detail, at) VALUES('repo', 'edge', 'ㄴ', 'me/edge', ?)", NOW)
    tracker.setting_set(conn, "team.orphans", json.dumps({"issue": [160], "issue_log": 2}))
    st = teamsync.status(conn, now=_today("14:03"))
    assert st["joined"] is True
    assert (st["login"], st["epoch"], st["head"], st["cursor"]) == ("alice", "e0", "40", "38")
    assert (st["last_pull"], st["last_push"]) == (_today("14:02"), _today("14:01"))
    assert (st["state"], st["state_label"], st["warn"]) == ("ok", "맞음", False)
    assert st["outbox"] == 1 and st["held"] == []
    assert [p["issue_id"] for p in st["pending"]] == [20001]
    assert [(c["kind"], c["key"], c["rule"]) for c in st["conflicts"]] == [("repo", "edge", "ㄴ")]
    assert st["orphans"] == {"issue": [160], "issue_log": 2}
    assert st["issue_left"] == 20_000 - CAROL                    # 상한 − 쓴 가장 큰 번호(서버 다음 번호 − 1)


def test_status_issue_left_unknown_before_catch_up(conn):
    tracker.setting_set(conn, "team.caught_up", "")
    assert teamsync.status(conn)["issue_left"] is None


@pytest.mark.parametrize("setup, state, label", [
    ({"team.down_until": "2999-01-01T00:00:00"}, "down", "끊김"),
    ({"team.state": "refused"}, "refused", "연결 거절"),
    ({"team.state": "upgrade"}, "upgrade", "갱신 필요"),
    ({"team.state": "left"}, "left", "떠남"),
])
def test_status_state_labels(conn, setup, state, label):
    for k, v in setup.items():
        tracker.setting_set(conn, k, v)
    st = teamsync.status(conn, now=_today("14:05"))
    assert (st["state"], st["state_label"]) == (state, label)


def test_status_warn_when_down_over_ten_minutes_or_held(conn):
    tracker.setting_set(conn, "team.down_until", _today("15:00"))
    assert teamsync.status(conn, now=_today("14:10"))["warn"] is False      # 마지막 맞춤에서 8분
    assert teamsync.status(conn, now=_today("14:13"))["warn"] is True       # 11분
    tracker.setting_set(conn, "team.down_until", "")
    assert teamsync.status(conn, now=_today("14:13"))["warn"] is False
    _held(conn)
    st = teamsync.status(conn, now=_today("14:13"))
    assert st["warn"] is True and [h["issue_id"] for h in st["held"]] == [BOB]


def test_status_warn_when_pull_stuck_even_after_push_success(conn):
    """결함 9(판 5) — 받기 넣기가 계속 실패해 `team.pull_fail` 이 서 있으면, 보내기가 성공해 끊김 표시가 지워지고
    `team.last_push` 가 새로워져도 마지막 받기에서 `WARN_DOWN_SEC` 가 지나면 `warn` 이 선다."""
    tracker.setting_set(conn, "team.pull_fail", "38")
    tracker.setting_set(conn, "team.last_push", _today("14:12"))       # 보내기는 1분 전에 성공했다
    st = teamsync.status(conn, now=_today("14:10"))                     # 마지막 받기에서 8분
    assert (st["state"], st["pull_stuck"], st["warn"]) == ("ok", False, False)
    st = teamsync.status(conn, now=_today("14:13"))                     # 11분
    assert (st["state"], st["pull_stuck"], st["warn"]) == ("ok", True, True)
    tracker.setting_set(conn, "team.pull_fail", "")                       # 넣기가 다시 됐다
    assert teamsync.status(conn, now=_today("14:13"))["warn"] is False


def test_status_warn_on_held_promotion(conn):
    _x(conn, "INSERT INTO team_pending(issue_id, at, op_id, body, state, error)"
             " VALUES(20001, ?, 'op', '{}', 'held', '422 not_team')", NOW)
    assert teamsync.status(conn)["warn"] is True


# ── /team ─────────────────────────────────────────────────────────────

def _team_page():
    with LiveConsole() as c:
        return c.get("/team")


def test_team_page_in_step(conn):
    code, page = _team_page()
    assert code == 200
    assert "맞음" in page and "서버와 맞다 — 할 일이 없다" in page
    assert "alice" in page and "e0" in page and "보낼 것 0" in page
    assert "남은 팀 이슈 번호" in page and f"{20_000 - CAROL:,}" in page
    assert "지금 맞추기" in page and 'action="/team/held"' in page


def test_team_page_down(conn):
    tracker.setting_set(conn, "team.down_until", "2099-01-01T00:00:00")
    code, page = _team_page()
    assert code == 200 and "끊김" in page
    assert "서버에 닿지 않는다" in page and "로컬 쓰기와 세션은 그대로 돈다" in page


def test_team_page_pull_stuck(conn):
    """결함 9 — 받기 멈춤이 `/team` 에 한 줄로 선다."""
    tracker.setting_set(conn, "team.pull_fail", "38")
    tracker.setting_set(conn, "team.last_pull", "2026-01-01T00:00:00")
    code, page = _team_page()
    assert code == 200 and "받기가 멈췄다" in page and "서버와 맞다 — 할 일이 없다" not in page


def test_team_page_held(conn):
    oid = _held(conn, error="rejected: 싫다")
    code, page = _team_page()
    assert code == 200 and "막힌 줄 1" in page
    assert "서버가 받지 않은 줄이 있다 — 줄마다 다시 보내거나, 버리고 서버 것으로 맞춘다" in page
    assert "rejected: 싫다" in page and f"/issues/{BOB}" in page
    assert "다시 보내기" in page and "버리고 서버 것으로 맞추기" in page
    assert f'name="oid" value="{oid}"' in page


def test_team_page_refused(conn):
    tracker.setting_set(conn, "team.state", "refused")
    code, page = _team_page()
    assert code == 200 and "연결 거절" in page
    assert "토큰을 다시 받아" in page and "watchdog team check" in page


def test_team_page_upgrade(conn):
    tracker.setting_set(conn, "team.state", "upgrade")
    code, page = _team_page()
    assert code == 200 and "갱신 필요" in page
    assert "관제소를 새 버전으로 갱신한 뒤 watchdog team check" in page


def test_team_page_left(conn):
    tracker.setting_set(conn, "team.state", "left")
    code, page = _team_page()
    assert code == 200 and "떠남" in page
    assert "팀 사본은 읽기 전용이다" in page and "watchdog team join" in page


def test_team_page_pending_conflicts_orphans(conn):
    _x(conn, "INSERT INTO team_pending(issue_id, at, op_id, body, state, error)"
             " VALUES(20001, ?, 'op', '{}', 'held', '422 not_team')", NOW)
    _x(conn, "INSERT INTO team_conflict(kind, key, rule, detail, at) VALUES('repo', 'edge', 'ㄴ', 'me/edge', ?)", NOW)
    tracker.setting_set(conn, "team.orphans", json.dumps({"issue": [160], "issue_log": 2}))
    code, page = _team_page()
    assert code == 200
    assert "올라갈 차례" in page and "422 not_team" in page and "다시 올리기" in page
    assert "부딪힘" in page and "me/edge" in page
    assert "서버에 없는 팀 기록" in page and "/issues/160" in page and "issue_log 2" in page


def test_team_page_not_joined(plain):
    code, page = _team_page()
    assert code == 200 and "팀에 합류하지 않았다" in page and "지금 맞추기" not in page


def test_post_retry_and_drop(conn, monkeypatch):
    oid = _held(conn)
    with LiveConsole() as c:
        code, loc, _ = c.post("/team/held", {"action": "retry", "oid": str(oid)}, token=TOKEN)
        assert code == 302 and loc.startswith("/team")
        assert conn.execute("SELECT state FROM sync_outbox WHERE id=?", (oid,)).fetchone()[0] == "pending"
        _x(conn, "UPDATE sync_outbox SET state='held' WHERE id=?", oid)
        monkeypatch.setattr(teampush, "_refetch_issue", lambda c_, iid: iid == BOB)
        code, loc, _ = c.post("/team/held", {"action": "drop", "oid": str(oid)}, token=TOKEN)
        assert code == 302 and loc.startswith("/team")
    assert tuple(conn.execute("SELECT state, error FROM sync_outbox WHERE id=?", (oid,)).fetchone()) == \
        ("done", "dropped")


def test_post_drop_refetch_fail_keeps_held(conn, monkeypatch):
    oid = _held(conn)
    monkeypatch.setattr(teampush, "_refetch_issue", lambda c_, iid: False)
    with LiveConsole() as c:
        code, loc, _ = c.post("/team/held", {"action": "drop", "oid": str(oid)}, token=TOKEN)
        assert code == 302
        _code, page = c.get(loc)
    assert conn.execute("SELECT state FROM sync_outbox WHERE id=?", (oid,)).fetchone()[0] == "held"
    assert "서버 것을 받지 못했다" in page


def test_post_raise_pending_and_sync(conn):
    _x(conn, "INSERT INTO team_pending(issue_id, at, op_id, body, state, error)"
             " VALUES(20001, ?, 'op', '{}', 'held', '422 not_team')", NOW)
    teamsync._SYNC_NOW.clear()
    with LiveConsole() as c:
        code, loc, _ = c.post("/team/held", {"action": "raise", "iid": "20001"}, token=TOKEN)
        assert code == 302 and loc.startswith("/team")
        code, loc, _ = c.post("/team/held", {"action": "sync"}, token=TOKEN)
        assert code == 302 and loc.startswith("/team")
    assert tuple(conn.execute("SELECT state, error FROM team_pending").fetchone()) == ("wait", "")
    assert teamsync._SYNC_NOW.is_set()
    teamsync._SYNC_NOW.clear()


def test_post_refuses_bad_token_and_action(conn):
    oid = _held(conn)
    with LiveConsole() as c:
        code, _loc, _ = c.post("/team/held", {"action": "retry", "oid": str(oid)}, token="nope")
        assert code == 403
        code, _loc, _ = c.post("/team/held", {"action": "boom"}, token=TOKEN)
        assert code == 400
    assert conn.execute("SELECT state FROM sync_outbox WHERE id=?", (oid,)).fetchone()[0] == "held"


def test_handle_post_unit(conn):
    oid = _held(conn)
    assert team_page.handle_post("retry", {"oid": [str(oid)]})[0] == 302
    assert team_page.handle_post("retry", {"oid": ["x"]})[0] == 400


# ── 이슈 목록 ─────────────────────────────────────────────────────────

def test_team_line(conn):
    line = issues.team_line(conn)
    assert "팀 서버 — 맞춤 14:02 · 보낼 것 0" in line and "/team" in line and "warn" not in line
    _held(conn)
    assert "warn" in issues.team_line(conn)


def test_issues_head_line_on_both_views(conn):
    with LiveConsole() as c:
        _code, flow = c.get("/issues")
        _code, listed = c.get("/issues?view=list")
    assert "팀 서버 — 맞춤 14:02" in flow
    assert "팀 서버 — 맞춤 14:02" in listed


def test_list_team_filter(conn):
    own = _personal(conn)
    with LiveConsole() as c:
        _code, mine = c.get("/issues?team=mine")
        _code, none = c.get("/issues?team=none")
        _code, others = c.get("/issues?team=others")
        _code, plain_list = c.get("/issues?view=list")
    assert f"팀 일 {MINE}" in mine and f"팀 일 {BOB}" not in mine and "개인 일" not in mine
    assert f"팀 일 {NOBODY}" in none and f"팀 일 {MINE}" not in none
    assert f"팀 일 {BOB}" in others and f"팀 일 {CAROL}" in others and f"팀 일 {MINE}" not in others
    assert f"팀 일 {NOBODY}" not in others and "개인 일" not in others
    assert "개인 일" in plain_list and own
    assert "team=mine" in plain_list and "내 담당" in plain_list and "남의 담당" in plain_list


def test_list_team_filter_does_not_fold_to_others_tail(conn):
    """「팀」 거르기는 사슬을 접지 않는다(최종 리뷰 Q4b) — 접으면 대표 행이 사슬의 말단(남의 담당 후속)이라 「내 담당」에 남의
    행이 뜬다. 「요건」 거르기와 같은 이유다."""
    team_fixture.team_issue(conn, 160, title="내가 끝낸 일", size="S", assignee="alice", state="done")
    team_fixture.team_issue(conn, 161, title="남의 후속 일", size="S", assignee="bob", parent_id=160)
    with LiveConsole() as c:
        _code, mine = c.get("/issues?team=mine")
    assert f"팀 일 {MINE}" in mine and "남의 후속 일" not in mine


# ── 이슈 상세 ─────────────────────────────────────────────────────────

def test_detail_marks(conn):
    own = _personal(conn)
    with LiveConsole() as c:
        _code, bob = c.get(f"/issues/{BOB}")
        _code, carol = c.get(f"/issues/{CAROL}")
        _code, nobody = c.get(f"/issues/{NOBODY}")
        _code, personal = c.get(f"/issues/{own}")
    assert 'data-teammark="팀 · 담당 bob"' in bob
    assert 'data-teammark="팀 · 담당(꺼짐) carol"' in carol
    assert 'data-teammark="팀 · 담당 없음"' in nobody
    assert 'data-teammark="개인"' in personal and "팀 · 담당" not in personal


def test_detail_assignee_field_and_set(conn):
    with LiveConsole() as c:
        _code, page = c.get(f"/issues/{BOB}")
        assert "팀 담당" in page and 'name="assignee"' in page and '<option value="alice"' in page
        assert '<option value="carol"' not in page or 'value="carol" selected' in page   # 꺼진 사람은 고를 수 없다
        code, loc, _ = c.post(f"/issues/{BOB}/set", {"set": "assignee", "assignee": "alice"}, token=TOKEN)
        assert code == 302, (code, loc)
        assert tracker.get(conn, BOB)["assignee"] == "alice"
        code, _loc, page = c.post(f"/issues/{BOB}/set", {"set": "assignee", "assignee": "carol"}, token=TOKEN)
        assert code == 400 and "팀 사람이 아니다: carol" in page
        assert tracker.get(conn, BOB)["assignee"] == "alice"
        code, _loc, _ = c.post(f"/issues/{BOB}/set", {"set": "assignee"}, token=TOKEN)      # 비우기
        assert code == 302 and tracker.get(conn, BOB)["assignee"] == ""


def test_personal_detail_has_no_assignee_field(conn):
    own = _personal(conn)
    with LiveConsole() as c:
        _code, page = c.get(f"/issues/{own}")
    assert 'name="assignee"' not in page and "팀 담당" not in page


# ── 번호 후보 카드 ────────────────────────────────────────────────────

def test_jump_card_marks(conn):
    own = _personal(conn)
    targets, _ = jump.lookup(f"{BOB}")
    (issue,) = [t for t in targets if t.kind == "issue"]
    assert issue.detail.endswith("팀 · 담당 bob")
    targets, _ = jump.lookup(f"#{own}")
    assert targets[0].detail.endswith("개인")
    assert "팀 · 담당 bob" in jump.card_html(jump.lookup(f"#{BOB}")[0])


# ── 새 이슈 판 ────────────────────────────────────────────────────────

def test_new_issue_form_team_group_first(conn):
    _project(conn, "mine", team=0)
    _project(conn, "edge", team=1)
    html = newissue.block("t", "/issues")
    assert "팀" in html and 'name="project"' in html
    team_at = html.index('data-ni-pgroup="team"')
    assert team_at < html.index('data-ni-pgroup="own"')
    assert html.index("edge 이름") > team_at and html.index("edge 이름") < html.index('data-ni-pgroup="own"')
    assert html.index("mine 이름") > html.index('data-ni-pgroup="own"')


def test_new_issue_form_project_reaches_create(conn):
    pid = _project(conn, "mine", team=0)
    code, _ans, loc = newissue.handle_post({"text": ["개인 프로젝트 일"], "back": ["/issues"],
                                            "project": [str(pid)]}, [])
    assert code == 200 and "added=" in loc
    iid = int(loc.rsplit("added=", 1)[1])
    assert [r[0] for r in conn.execute("SELECT project_id FROM issue_project WHERE issue_id=?", (iid,))] == [pid]


# ── 합류하지 않은 콘솔 ────────────────────────────────────────────────

def test_not_joined_has_no_new_marks(plain):
    _project(plain, "edge", team=1)
    own = _personal(plain)
    assert issues.team_line(plain) == ""
    with LiveConsole() as c:
        _code, flow = c.get("/issues")
        _code, listed = c.get("/issues?view=list")
        _code, detail = c.get(f"/issues/{own}")
        _code, home = c.get("/")
    for page in (flow, listed, detail, home):
        assert "팀 서버 —" not in page
        assert 'href="/team"' not in page
    assert "team=mine" not in listed and "내 담당" not in listed
    assert "data-teammark" not in detail and "팀 · 담당" not in detail and "팀 담당" not in detail
    targets, _ = jump.lookup(f"#{own}")
    assert not targets[0].detail.endswith("개인")
    assert 'data-ni-pgroup' not in newissue.block("t", "/issues")


def test_not_joined_status_does_not_load_teamsync_from_issues(plain, monkeypatch):
    """합류하지 않은 DB 에서 머리 줄과 표지는 `teamsync` 를 부르지 않는다(값싼 합류 판정이 먼저다)."""
    monkeypatch.setattr(teamsync, "status", lambda *a, **kw: pytest.fail("합류 안 한 DB 에서 status 를 불렀다"))
    assert issues.team_line(plain) == ""
