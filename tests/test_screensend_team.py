"""화면 보내기 — 관제소 담당자(`screensend.keeper`, 팀 설정 `team.console_keeper`, 이슈 #20110 작업 6·7, 판단 43·46·47·51·52).

팀 설정과 사람은 서버가 낸 변경을 `teamapply` 로 넣어 꾸민다 — 콘솔에 닿는 길 그대로다. 서버 쪽(고르는 칸·값 검사)은
`tests/test_server_portal.py` 가 잰다. 담당자에게 보내기(`POST /issues/new` 의 `to=keeper`)는 진짜 라우트를 지나고 팀 서버는 `FakeApi` 이거나
(끝에서 끝 둘은) 하위 프로세스로 띄운 시험 서버다.
"""
import datetime
import json
import sqlite3
import threading
import time

import pytest

import batch
import config
import console
import defaults
import dispatch
import inbox
import issue_file
import issue_triage
import issues
import newissue
import pan_ledger
import screensend
import sessguard
import steward
import team_fixture
import teamapi
import teamapply
import teampromote
import teampush
import teamschema
import teamsync
import tracker
from helpers import LiveConsole
from server import settings
from team_server import ServerProc, console_site
from test_newissue_2344 import _json as _send
from test_team_create import _project, _server_issue

NOW = datetime.datetime(2026, 12, 8, 18, 0, 0)
SELF = "selfrepo"
SID = "aaaaaaaa-1111-4222-8333-444444444444"
KEY = "team.console_keeper"


@pytest.fixture(autouse=True)
def _self_repo(monkeypatch):
    monkeypatch.setattr(config, "SELF_REPO", (SELF, ""))
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "dflt")


def _pull(conn, *rows):
    """서버가 낸 변경(개체, 일, data)을 받은 것처럼 차례로 넣는다."""
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="alice", after=[], seen=None)
    with teamschema.applying(conn, "t"):
        for n, (entity, op, data) in enumerate(rows, 1):
            teamapply.apply(conn, {"seq": n, "tx": n, "at": "2026-12-08T10:00:00", "by": "root", "via": "web",
                                   "entity": entity, "op": op, "id": data.get("key") or data.get("login"),
                                   "issue_id": None, "fields": [], "data": data}, ctx)


def _person(login, off=0, op="upsert"):
    return "person", op, {"login": login, "name": login, "disabled": off}


def _keeper(login):
    return "setting", "upsert", {"key": KEY, "value": login}


@pytest.fixture
def team(conn):
    """합류한 콘솔(나는 alice) — 켜진 사람 alice·bob, 담당자 bob."""
    team_fixture.joined(conn)
    _pull(conn, _person("alice"), _person("bob"), _keeper("bob"))
    return conn


def _field(conn):
    iid = tracker.create(conn, "[기술지원] 2026-12-05 사이트", size="S", tags=f"기술지원,repo:{SELF}")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=SID, bg_id="b0000001")
    return iid


def _dests(conn):
    return screensend.dests(conn, agents={}, now=NOW)


def test_console_reads_the_key_the_server_writes():
    assert KEY in settings.BY_KEY


def test_member_gets_the_keeper_and_it_is_always_the_default(team, monkeypatch):
    assert screensend.keeper(team) == "bob"
    d = _dests(team)
    assert (d["keeper"], d["default"]) == ("bob", "keeper")
    iid = _field(team)                                              # 관제소 저장소 기술지원(기본값 ②)
    assert _dests(team)["default"] == "keeper"
    tracker.add_session_chat(team, iid, SID, "m1", "socket", screensend.HEAD + " 앞서 보낸 글", [], state="sent")
    d = _dests(team)                                                # 마지막에 보낸 곳(기본값 ①)
    assert d["default"] == "keeper" and [f["iid"] for f in d["fields"]] == [iid]
    monkeypatch.setattr(config, "SELF_REPO", ("", ""))              # 관제소 저장소가 없는 콘솔
    assert _dests(team)["default"] == "keeper"


def test_the_keeper_sees_the_window_without_a_keeper(team):
    for spelled in ("alice", "Alice"):                              # GitHub 아이디는 대소문자를 안 가린다
        _pull(team, _keeper(spelled))
        assert screensend.keeper(team) == ""
    iid = _field(team)
    d = _dests(team)
    assert (d["keeper"], d["default"]) == ("", f"field:{iid}")


def test_empty_or_missing_setting_gives_no_keeper(conn):
    team_fixture.joined(conn)
    _pull(conn, _person("alice"), _person("bob"))
    assert screensend.keeper(conn) == ""                            # 옛 서버 — 키가 온 적이 없다
    d = _dests(conn)
    assert (d["keeper"], d["default"]) == ("", "new")
    _pull(conn, _keeper("bob"), _keeper(""))                        # 정했다가 비웠다
    assert screensend.keeper(conn) == ""


def test_a_console_outside_the_team_has_no_keeper(conn):
    assert screensend.keeper(conn) == ""                            # 합류 전 — 팀 사람 표도 없다
    tracker.setting_set(conn, "team.srv." + KEY, "bob")
    d = _dests(conn)
    assert (d["keeper"], d["default"]) == ("", "new")


def test_a_console_that_does_not_know_its_own_login_has_no_keeper(team):
    tracker.setting_set(team, "team.login", "")
    assert screensend.keeper(team) == ""


def test_a_console_that_left_the_team_has_no_keeper(team):
    teamsync.set_setting(team, "team.state", "left")
    assert screensend.keeper(team) == ""


def test_turned_off_or_deleted_keeper_is_ignored_until_back_on(team):
    _pull(team, _person("bob", off=1))
    assert screensend.keeper(team) == "" and _dests(team)["default"] == "new"
    _pull(team, _person("bob"))
    assert screensend.keeper(team) == "bob"
    _pull(team, _person("bob", off=1, op="delete"))
    assert screensend.keeper(team) == ""


def test_keeper_follows_the_current_spelling_of_the_login(team):
    """첫 로그인이 아이디를 GitHub 의 꼴로 고치면 옛 꼴의 행이 사본에 켜진 채 남는다 — 새 꼴의 행이 정본이다."""
    _pull(team, _person("BOB"))
    assert screensend.keeper(team) == "BOB"
    _pull(team, _person("BOB", off=1))
    assert screensend.keeper(team) == ""


# ── 담당자에게 보내기(작업 7) ────────────────────────────────────────────────

TEXT = "목록이 안 보인다\n둘째 줄\n\n화면: /issues (이슈) · 1280×900\n자리: (화면 전체)\n그림: screen-20261208-180000.jpg"
PIC = [("files", "screen-20261208-180000.jpg", b"\xff\xd8\xffJPEG")]
TO = [("to", "keeper"), ("text", TEXT)]


def _rows(conn, sql, *args):
    return [tuple(r) for r in conn.execute(sql, args)]


def _n(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


def _new_issue(**kw):
    """팀 서버가 만든 이슈 행 — 이 길이 보낸 것 그대로."""
    title, _, body = TEXT.partition("\n")
    return _server_issue(**{"title": title, "body": body, "size": "M", "tags": "", "assignee": "bob", "src_detail": "화면 보내기", **kw})


SERVER_FILE = {"id": 700, "issue_id": 150, "name": PIC[0][1], "bytes": 7, "created": "2026-12-08T18:00:00", "note": "", "evidence": 0,
               "sha256": "0" * 64}


@pytest.fixture
def member(team, monkeypatch):
    """담당자가 bob 인 팀원 콘솔 — 팀 프로젝트 「관제소」가 있고, 세션은 무엇으로도 안 뜬다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **kw: pytest.fail("세션을 띄우지 않아야 한다"))
    _project(team, screensend.PROJECT)
    return team


def _api(monkeypatch, *, issue=(201, None), file=(201, {"file": SERVER_FILE})):
    return (team_fixture.FakeApi(monkeypatch).on("POST", "/issues", issue[0], issue[1] or {"issue": _new_issue()})
            .on("POST", "/issues/150/files", *file))


def _creates(api):
    return [json.loads(c[2]) for c in api.calls if c[:2] == ("POST", "/issues")]


def test_member_sends_to_the_keeper_as_a_team_issue(member, monkeypatch):
    api = _api(monkeypatch)
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO, PIC)
    assert (st, r["ok"], r["team"], r["issue"], r["keeper"], r["launched"]) == (200, True, "sent", 150, "bob", False)
    assert (r["uploaded"], r["failed"]) == ([PIC[0][1]], [])
    (body,) = _creates(api)
    assert (body["fields"]["assignee"], body["projects"], body["src"]) == ("bob", ["watchdog"], {"kind": "web", "detail": "화면 보내기"})
    assert (body["fields"]["tags"], body["fields"]["owner"], body["fields"]["parent_id"]) == ("", "", None)
    assert body["fields"]["title"] == "목록이 안 보인다" and body["fields"]["body"].endswith("\n그림: " + PIC[0][1])
    row = tracker.get(member, 150)
    assert (row["assignee"], row["src_kind"], row["src_detail"]) == ("bob", *tracker.SCREEN_SEND_SRC)
    assert _rows(member, "SELECT p.key FROM issue_project ip JOIN project p ON p.id=ip.project_id WHERE ip.issue_id=150") == [("watchdog",)]


def test_the_browser_cannot_choose_the_person_or_start_work(member, monkeypatch):
    """받는 사람·프로젝트·띄우기·저장소·처리 주체를 실어도 안 읽는다. 처리 주체가 「클로드」인 팀 이슈는 담당자의 콘솔이 저절로 띄운다
    (`tracker.launch_queue`) — 보내는 사람의 등록 기본값으로도 새지 않는다."""
    tracker.setting_set(member, "issue.owner", "claude")
    tracker.setting_set(member, "issue.tags", "내태그,repo:selfrepo")
    assert defaults.load(member, "issue")["issue.owner"] == "claude"
    other = _project(member, "other")
    api = _api(monkeypatch)
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO + [("launch", "1"), ("refine", "1"), ("to_claude", "1"), ("repo", "dflt"), ("assignee", "alice"),
                                              ("keeper", "alice"), ("project", str(other)), ("parent", "1"), ("home", "repos")], PIC)
    assert (st, r["team"], r["launched"]) == (200, "sent", False)
    (body,) = _creates(api)
    assert (body["fields"]["assignee"], body["fields"]["owner"], body["fields"]["tags"], body["projects"]) == ("bob", "", "", ["watchdog"])
    assert _rows(member, "SELECT * FROM issue_session") == []
    tracker.setting_set(member, "team.login", "bob")                # 같은 이슈를 담당자의 콘솔이 받았다
    assert tracker.launch_queue(member, limit=None) == []


@pytest.mark.parametrize("people", [[_keeper("")], [_keeper("alice")], [_person("bob", off=1)]])
def test_no_keeper_creates_nothing(member, monkeypatch, people):
    """창을 연 뒤 담당자가 사라졌다 — 비웠거나, 나 자신이 됐거나, 꺼졌다."""
    _pull(member, *people)
    api = _api(monkeypatch)
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO, PIC)
    assert st == 400 and not r["ok"] and "관제소 담당자" in r["why"]
    assert _n(member) == 0 and api.calls == []


@pytest.mark.parametrize("how", ["none", "personal"])
def test_no_team_project_says_why_and_creates_nothing(member, monkeypatch, how):
    member.execute("DELETE FROM project" if how == "none" else "UPDATE project SET team=0")
    member.commit()
    api = _api(monkeypatch)
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO, PIC)
    assert st == 400 and "watchdog" in r["why"] and "관리자" in r["why"]
    assert _n(member) == 0 and api.calls == []


def test_unknown_destination_or_empty_text_creates_nothing(member, monkeypatch):
    api = _api(monkeypatch)
    with LiveConsole() as c:
        assert _send(c, "/issues/new", [("to", "bob"), ("text", TEXT)])[0] == 400
        assert _send(c, "/issues/new", [("to", "keeper"), ("text", " \n ")], PIC)[0] == 400
    assert _n(member) == 0 and api.calls == []


def test_unreachable_server_keeps_it_queued(member, monkeypatch):
    team_fixture.FakeApi(monkeypatch)                               # 답 없음 = 못 닿음
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO, PIC)
    assert (st, r["ok"], r["team"]) == (200, True, "queued") and r["issue"] >= 20_001 and r["uploaded"] == [PIC[0][1]]
    (pend,) = _rows(member, "SELECT issue_id, state, body FROM team_pending")
    assert pend[:2] == (r["issue"], "wait") and json.loads(pend[2])["fields"]["assignee"] == "bob"


def test_picture_left_in_the_outbox_is_late(member, monkeypatch):
    _api(monkeypatch, file=(503, {"error": "db_busy"}))
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO, PIC)
    assert (st, r["ok"], r["team"], r["issue"], r["uploaded"]) == (200, True, "piclate", 150, [PIC[0][1]])
    assert _rows(member, "SELECT entity, state FROM sync_outbox") == [("file", "pending")]


def test_picture_the_server_refused_for_good_is_not_called_late(member, monkeypatch):
    """다시 보내도 같을 거절이면 보낼 칸이 막히고, 첫 답도 다시 누른 답도 그림이 안 갔다고 말한다."""
    api = _api(monkeypatch, file=(413, {"error": "too_large", "message": "상한을 넘는다"}))
    with LiveConsole() as c:
        got = [_send(c, "/issues/new", TO, PIC)[1] for _ in range(2)]
    for r in got:
        assert (r["ok"], r["team"], r["issue"], r["failed"]) == (False, "picrefused", 150, []) and r["why"] == "413 too_large 상한을 넘는다"
    assert _rows(member, "SELECT entity, state FROM sync_outbox ORDER BY id") == [("file", "held"), ("log", "pending")]
    assert sum(c[1] == "/issues/150/files" for c in api.calls) == 1


def test_the_keeper_can_read_that_the_picture_was_refused(srv, member, monkeypatch):
    """그림이 안 온다는 로그 한 줄이 보통 길로 팀 서버에 간다 — 막힌 그림 줄이 그 줄을 붙들지 않고, 또 눌러도 한 줄이다."""
    teamsync.set_setting(member, "team.epoch", srv.epoch)
    real = teamapi.call
    monkeypatch.setattr(teamapi, "call", lambda m, p, **kw: (413, {"error": "too_large", "message": "상한을 넘는다"}, {}) if p.endswith("/files")
                        else real(m, p, **kw))
    with LiveConsole() as c:
        got = [_send(c, "/issues/new", TO, PIC)[1] for _ in range(2)]
    assert [r["team"] for r in got] == ["picrefused"] * 2
    teampush.push_once(member)
    db = srv.db()
    try:
        assert _rows(db, "SELECT issue_id, text FROM issue_log") == [
            (got[0]["issue"], f"[첨부 실패] 1개 — {PIC[0][1]}: 팀 서버가 받지 않았다(413 too_large 상한을 넘는다)")]
    finally:
        db.close()


def test_picture_that_could_not_be_stored_is_not_called_late(member, monkeypatch):
    _api(monkeypatch)
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO, [("files", PIC[0][1], b"")])
    assert (st, r["ok"], r["team"], r["issue"]) == (200, False, "sent", 150) and [f["name"] for f in r["failed"]] == [PIC[0][1]]


@pytest.mark.parametrize("error,says", [("not_team", "서버의 까닭"), ("unknown_project", "서버의 까닭"),
                                        ("unknown_person", "「관제소 담당자」를 다시 고른")])
def test_refused_stays_here_and_never_waits_to_go(member, monkeypatch, error, says):
    """서버가 받지 않은 것은 올라갈 차례에 안 선다 — 저절로 가지 않는 것을 「닿으면 간다」고 하지 않는다. 아이디가 바뀐 담당자도 같다."""
    api = _api(monkeypatch, issue=(422, {"error": error, "message": "서버의 까닭"}))
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO, PIC)
    assert (st, r["ok"], r["team"]) == (200, False, "refused") and r["issue"] >= 20_001 and r["uploaded"] == [PIC[0][1]]
    assert says in r["why"]
    assert _rows(member, "SELECT * FROM team_pending") == [] and tracker.get(member, r["issue"])["assignee"] == ""
    assert _rows(member, "SELECT text FROM issue_log WHERE issue_id=?", r["issue"]) == [(newissue.NOT_SENT_HEAD + r["why"],)]
    assert len(_creates(api)) == 1
    assert _rows(member, "SELECT * FROM issue_project") == [] and not teampromote.offer(member, r["issue"])
    with LiveConsole() as c:                                        # 다시 눌러도 같은 까닭이고, 이슈도 로그도 하나다
        st, again = _send(c, "/issues/new", TO, PIC)
    assert (st, again) == (200, r) and len(_creates(api)) == 1 and _n(member) == 1


def test_other_team_creates_still_wait_when_the_person_is_unknown(member, monkeypatch):
    """거절을 바로 말하는 것은 이 길뿐이다 — 다른 팀 이슈 만들기는 종전대로 줄에 서고 올리기가 막혔다고 알린다."""
    _api(monkeypatch, issue=(422, {"error": "unknown_person", "message": "x"}))
    iid = tracker.create(member, "다른 길", size="S", projects=[tracker.project_get(member, "watchdog")["id"]], assignee="bob")
    assert _rows(member, "SELECT issue_id FROM team_pending") == [(iid,)]


def test_other_creates_refused_as_not_team_keep_the_project_and_the_log(member, monkeypatch):
    _api(monkeypatch, issue=(422, {"error": "not_team", "message": "x"}))
    iid = tracker.create(member, "다른 길", size="S", projects=[tracker.project_get(member, "watchdog")["id"]])
    assert _rows(member, "SELECT issue_id FROM issue_project") == [(iid,)] and teampromote.offer(member, iid)
    assert _rows(member, "SELECT text FROM issue_log") == [("팀 서버가 팀 이슈로 받지 않았다(x)",)]


@pytest.mark.parametrize("code,says", [(401, "연결 토큰"), (426, "새 버전으로 갱신")])
def test_rejected_console_says_what_to_fix_first(member, monkeypatch, code, says):
    """토큰이 거절됐거나 콘솔이 낡은 것은 못 닿은 것이 아니다 — 담아 두되 무엇을 고칠지 답한다. 두 번째는 서버를 부르지도 않는다."""
    _api(monkeypatch, issue=(code, {"error": "x"}))
    with LiveConsole() as c:
        got = [_send(c, "/issues/new", [("to", "keeper"), ("text", t)])[1] for t in ("하나", "둘", "하나")]
    assert [(r["ok"], r["team"], says in r["why"]) for r in got] == [(True, "queued", True)] * 3 and got[0] == got[2] and _n(member) == 2


def test_request_stuck_on_its_way_up_is_not_called_queued(member, monkeypatch):
    """올라가다 막힌 것(`held`)은 저절로 안 간다."""
    team_fixture.FakeApi(monkeypatch)
    with LiveConsole() as c:
        first = _send(c, "/issues/new", TO)[1]
        assert (first["team"], first["why"]) == ("queued", "")
        member.execute("UPDATE team_pending SET state='held', error='막힌 까닭'")
        member.commit()
        r = _send(c, "/issues/new", TO)[1]
    assert (r["ok"], r["team"], r["issue"], r["why"]) == (False, "refused", first["issue"], "막힌 까닭")


def test_second_press_after_a_lost_answer_is_the_same_issue(member, monkeypatch):
    """팀 이슈는 생겼는데 답이 브라우저에 안 닿았다 — 곧바로 다시 누르면 같은 이슈이고 그림도 한 장이다."""
    api = _api(monkeypatch)
    with LiveConsole() as c:
        first = _send(c, "/issues/new", TO, PIC)[1]
        st, r = _send(c, "/issues/new", TO, PIC)
    assert st == 200 and (r["team"], r["issue"], r["uploaded"]) == (first["team"], first["issue"], first["uploaded"]) == ("sent", 150, [PIC[0][1]])
    assert len(_creates(api)) == 1 and _n(member) == 1 and _rows(member, "SELECT id FROM issue_file") == [(700,)]


def test_two_presses_at_once_make_one_issue(member, monkeypatch):
    """팀 서버가 답하는 동안(최대 5초) 둘째가 들어온다 — 첫째가 끝난 뒤에 본다."""
    api, real = _api(monkeypatch), tracker._teamsync(member).create_remote

    def slow(*a, **kw):
        time.sleep(0.4)
        return real(*a, **kw)
    monkeypatch.setattr(teamsync, "create_remote", slow)
    got = []
    with LiveConsole() as c:
        ts = [threading.Thread(target=lambda: got.append(_send(c, "/issues/new", TO, PIC))) for _ in range(2)]
        [t.start() for t in ts]
        [t.join(20) for t in ts]
    assert [(st, r["team"], r["issue"]) for st, r in got] == [(200, "sent", 150)] * 2
    assert len(_creates(api)) == 1 and _n(member) == 1 and len(_rows(member, "SELECT id FROM issue_file")) == 1


def _age(conn, sec):
    """지금 있는 이슈들을 `sec` 초 전에 만든 것으로 — 팀 번호의 행도 보낼 칸에 안 남게."""
    with teamschema.applying(conn, "t"):
        conn.execute("UPDATE issue SET created=?", (teamsync.plus(None, -sec),))
    conn.commit()


def test_second_press_during_a_slow_picture_is_the_same_issue(member, monkeypatch):
    """첫 요청이 그림을 올리느라 오래(`BLOB_TIMEOUT` 까지) 걸리는 동안 둘째가 들어온다 — 둘째가 볼 때 첫 이슈는 이미 오래됐다."""
    api, real, inside, go = _api(monkeypatch), issue_file.store_files, threading.Event(), threading.Event()

    def slow(conn, iid, files, notes, **kw):
        if files:
            inside.set()
            assert go.wait(10)
            _age(conn, teamsync.BLOB_TIMEOUT)
        return real(conn, iid, files, notes, **kw)
    monkeypatch.setattr(issue_file, "store_files", slow)
    got = []
    with LiveConsole() as c:
        def press():
            got.append(_send(c, "/issues/new", TO, PIC))
        a, b = threading.Thread(target=press), threading.Thread(target=press)
        a.start()
        assert inside.wait(10)
        b.start()
        time.sleep(0.3)
        go.set()
        a.join(20)
        b.join(20)
    assert [(st, r["team"], r["issue"]) for st, r in got] == [(200, "sent", 150)] * 2
    assert teamsync.BLOB_TIMEOUT > 10 and len(_creates(api)) == 1 and _rows(member, "SELECT id FROM issue_file") == [(700,)]


@pytest.mark.parametrize("sec,n", [(60, 1), (newissue.SAME_SEC + 60, 2)])
def test_resend_after_a_while(member, monkeypatch, sec, n):
    api = _api(monkeypatch)
    api.on("POST", "/issues", 201, {"issue": _new_issue(id=151)}).on("POST", "/issues/151/files", 503, {})
    with LiveConsole() as c:
        _send(c, "/issues/new", TO, PIC)
        _age(member, sec)
        r = _send(c, "/issues/new", TO, PIC)[1]
    assert (r["issue"], len(_creates(api))) == (149 + n, n)


def test_same_first_line_with_another_body_is_another_request(srv, member):
    """첫 줄이 같고 글이 다른 요청을 잇달아 보낸다 — 둘 다 서버에 담기고, 그대로 다시 보낸 것은 그 이슈다."""
    teamsync.set_setting(member, "team.epoch", srv.epoch)
    other = TEXT.replace("둘째 줄", "다른 일이다")
    with LiveConsole() as c:
        a, b, b2 = (_send(c, "/issues/new", [("to", "keeper"), ("text", t)])[1] for t in (TEXT, other, other))
    assert a["issue"] != b["issue"] == b2["issue"] and {a["team"], b["team"], b2["team"]} == {"sent"}
    db = srv.db()
    try:
        assert _rows(db, "SELECT title || char(10) || body FROM issue ORDER BY id") == [(TEXT,), (other,)]
    finally:
        db.close()


def test_window_new_issue_with_the_same_text_was_not_sent_to_the_keeper(member, monkeypatch):
    """그림을 뺀 같은 글을 「새 이슈」로 만든 뒤 담당자에게 보낸다 — 앞의 것은 담당자에게 간 적이 없다."""
    api = _api(monkeypatch)
    with LiveConsole() as c:
        mine = _send(c, "/issues/new", [("to", "new"), ("text", TEXT)])[1]["issue"]
        r = _send(c, "/issues/new", TO)[1]
    assert (r["team"], r["issue"]) == ("sent", 150) and r["issue"] != mine and len(_creates(api)) == 1


def test_a_personal_issue_with_the_same_title_is_another_one(member, monkeypatch):
    mine = tracker.create(member, "목록이 안 보인다", size="S", src=("web", "새 이슈 판"))
    _api(monkeypatch)
    with LiveConsole() as c:
        r = _send(c, "/issues/new", TO)[1]
    assert (r["team"], r["issue"]) == ("sent", 150) and r["issue"] != mine


def test_local_failure_after_the_server_made_it_is_an_error_answer(member, monkeypatch):
    """서버에는 생겼는데 내 콘솔에 못 적었다 — 500 이고 창은 「보내졌는지 모른다」고 한다(`errorOf`)."""
    _api(monkeypatch)
    monkeypatch.setattr(tracker, "_apply_created", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")))
    with LiveConsole() as c:
        st, r = _send(c, "/issues/new", TO, PIC)
    assert (st, r["ok"], r["issue"]) == (500, False, None) and "database is locked" in r["why"]


def test_window_new_issue_has_the_same_source_and_the_sheet_keeps_its_own(member, monkeypatch):
    with LiveConsole() as c:
        a = _send(c, "/issues/new", [("to", "new"), ("text", "창에서 만든 새 이슈")])[1]["issue"]
        b = _send(c, "/issues/new", [("text", "판에서 만든 새 이슈")])[1]["issue"]
    assert [tracker.get(member, i)["src_detail"] for i in (a, b)] == [tracker.SCREEN_SEND_SRC[1], newissue.SRC_DETAIL]
    assert tracker.SCREEN_SEND_SRC == ("web", "화면 보내기")


# ── 받은 요청은 사람이 누를 때만 시작한다(판단 47) ───────────────────────────

REQ, MINE, TEAMMATE = 150, 151, 152
LEDGER = f"머리 글\n{pan_ledger.BEGIN}\n## 판 장부\n크기: M\n판수: 1\n\n### 판 1/1 — 붙여 넣은 판\n크기: M\n상태: 기다림 2026-12-01 — 조건\n{pan_ledger.END}\n"


@pytest.fixture
def desk(conn, monkeypatch):
    """담당자 bob 의 콘솔 — 정리자는 실행 모드다. 받은 요청 하나(alice 가 보냈다)뿐이다."""
    team_fixture.joined(conn, login="bob")
    monkeypatch.setattr(tracker, "today_str", lambda: "2026-12-08")
    tracker.setting_set(conn, "steward.mode", "run")
    _screen_send(conn, REQ, "alice")
    return conn


def _screen_send(conn, iid, by, src=tracker.SCREEN_SEND_SRC, **kw):
    return team_fixture.team_issue(conn, iid, **{"size": "M", "assignee": "bob", "created_login": by, "src_kind": src[0], "src_detail": src[1], **kw})


def _picked(conn):
    """저절로 도는 두 일이 고르는 이슈 — (정리자, 분류 제안)."""
    return [r["id"] for r in steward.candidates(conn)], [r["id"] for r in issue_triage.candidates(conn)]


def test_a_received_request_wakes_nobody(desk):
    assert _picked(desk) == ([], []) and steward.has_work(desk) == (False, "볼 이슈 0건")
    assert not steward.is_candidate(desk, REQ)                      # 다른 이슈로 깬 정리자도 이것에는 손대지 못한다


def test_other_issues_stay_where_they_were(desk):
    """내가 화면 보내기로 만든 것(팀·개인), 다른 길로 나에게 온 팀 이슈는 그대로 후보다."""
    _screen_send(desk, MINE, "Bob")
    _screen_send(desk, TEAMMATE, "alice", src=("web", "새 이슈 판"))
    own = tracker.create(desk, "내 것", size="S", src=tracker.SCREEN_SEND_SRC)
    want = [MINE, TEAMMATE, own]
    steward_ids, triage_ids = _picked(desk)
    assert (steward_ids, sorted(triage_ids)) == (want, want) and steward.has_work(desk)[0]


PORTAL_SRC = ("web", tracker.PORTAL_MARK_HEAD + "carol")


def test_marks_and_portal_requests_are_received(desk):
    """화면 마킹 보내기(만든 사람이 남)와 팀 포털 마킹 요청(내 콘솔이 지었다)은 화면 보내기와 같이 받은 요청이다 — 보낸 사람은 포털이면 찍은 사람이다."""
    import flow
    mark, portal = 153, 154
    _screen_send(desk, mark, "alice", src=tracker.MARK_SEND_SRC)
    _screen_send(desk, portal, "bob", src=PORTAL_SRC)
    own_mark = _screen_send(desk, 155, "bob", src=tracker.MARK_SEND_SRC)         # 내가 보낸 마킹은 받은 것이 아니다
    local = tracker.create(desk, "내 콘솔이 지은 포털 요청", size="S", src=PORTAL_SRC)
    assert flow.received(desk) == {REQ: "alice", mark: "alice", portal: "carol", local: "carol"} and own_mark not in flow.received(desk)
    assert _picked(desk) == ([own_mark], [own_mark])                                # 받은 것은 저절로 안 고르고, 내가 보낸 것만 후보다
    assert [tracker.sent_src(tracker.get(desk, i)) for i in (REQ, mark, portal, own_mark)] == ["screen", "mark", "portal", "mark"]
    assert tracker.sent_src({"src_kind": "web", "src_detail": "새 이슈 판"}) == "" and tracker.sender_of(tracker.get(desk, mark)) == "alice"
    tracker.add_session(desk, portal, "i154x1", claude_sid=SID, bg_id="b0000002")      # 첫 세션이 붙으면 끝난다
    assert portal not in flow.received(desk)


def test_a_refused_request_goes_up_to_the_keeper(member):
    """서버가 안 받아 개인 이슈로 남은 보낸 요청은 팀으로 올릴 때 담당이 관제소 담당자다 — 보통 이슈는 올린 사람이다."""
    for src in (tracker.SCREEN_SEND_SRC, tracker.MARK_SEND_SRC):
        iid = tracker.create(member, "남은 요청", size="S", src=src)
        assert json.loads(teampromote._create_body(member, iid, op_id="x", promoted_from=iid))["fields"]["assignee"] == "bob"
    plain = tracker.create(member, "보통 이슈", size="S", src=("web", "새 이슈 판"))
    assert json.loads(teampromote._create_body(member, plain, op_id="y", promoted_from=plain))["fields"]["assignee"] == "alice"
    kept = tracker.create(member, "담당이 있다", size="S", src=tracker.MARK_SEND_SRC)
    member.execute("UPDATE issue SET assignee='alice' WHERE id=?", (kept,))
    member.commit()
    assert json.loads(teampromote._create_body(member, kept, op_id="z", promoted_from=kept))["fields"]["assignee"] == "alice"


def test_closing_a_waiting_request_stops_it(member, monkeypatch):
    """못 닿아 올라갈 차례에 선 보낸 요청을 닫으면 올라가지 않는다. 보통 팀 이슈는 닫아도 올라가고, 서버에 이미 만든 줄은 마저 올린다."""
    api = team_fixture.FakeApi(monkeypatch)
    pid = tracker.project_get(member, "watchdog")["id"]
    with LiveConsole() as c:
        sent = _send(c, "/issues/new", TO)[1]["issue"]
    marked = tracker.create(member, "마킹 요청", size="S", projects=[pid], assignee="bob", src=tracker.MARK_SEND_SRC)
    plain = tracker.create(member, "보통 팀 이슈", size="S", projects=[pid], assignee="bob")
    half = tracker.create(member, "만들다 만 요청", size="S", projects=[pid], assignee="bob", src=tracker.MARK_SEND_SRC)
    member.execute("UPDATE team_pending SET new_id=999 WHERE issue_id=?", (half,))
    assert {r[0] for r in _rows(member, "SELECT issue_id FROM team_pending")} == {sent, marked, plain, half}
    for iid in (sent, marked, plain, half):
        tracker.update(member, iid, state="done")
    api.on("POST", "/issues", 201, {"issue": _new_issue(id=151, title="보통 팀 이슈")})
    api.calls.clear()
    teamsync.mark_up(member)
    teampromote.auto_pending(member)
    assert [json.loads(c[2])["fields"]["title"] for c in api.calls if c[:2] == ("POST", "/issues")] == ["보통 팀 이슈"]
    left = {r[0] for r in _rows(member, "SELECT issue_id FROM team_pending")}
    assert not left & {sent, marked}                                  # 닫은 요청은 줄도 지워졌다
    assert half not in left or any(c[1] == "/issues/999" for c in api.calls)       # 서버에 이미 만든 줄은 마저 올린다


def test_received_is_about_me_and_ends_with_the_first_session(desk):
    def ids():
        return [r[0] for r in _rows(desk, "SELECT id FROM issue_task WHERE " + tracker.received_clause(desk, "issue_task.id"))]
    _screen_send(desk, MINE, "alice", assignee="carol")
    assert ids() == [REQ]
    tracker.add_session(desk, REQ, "i150x1", claude_sid=SID, bg_id="b0000001")
    assert ids() == []


def test_a_console_without_a_team_sees_no_received_request(conn):
    iid = tracker.create(conn, "내 것", size="S", src=tracker.SCREEN_SEND_SRC)
    assert _picked(conn) == ([iid], [iid])


@pytest.fixture
def fired(desk, monkeypatch):
    """띄운 세션의 자리 이름들 — 진짜로 띄우지는 않는다."""
    out = []
    monkeypatch.setattr(dispatch, "run_claude", lambda p, seq, *a, **kw: out.append(seq) or ("n", 0, "backgrounded · abcd1234"))
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **kw: {})
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **kw: [])
    return out


@pytest.mark.parametrize("how", ["verdict", "launch"])
def test_a_person_can_still_start_a_received_request(desk, monkeypatch, fired, how):
    """담당자가 판정 칸 「클로드」나 「띄우기」를 누르면 뜬다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        if how == "verdict":
            c.post(f"/issues/{REQ}/verdict", {"token": "tok", "verdict": "claude", "back": "/issues"})
        else:
            c.post(f"/issues/{REQ}/session", {"token": "tok", "fmt": "json"})
    assert fired == [f"i{REQ}x1"]


@pytest.mark.parametrize("by,reserved,state,woken", [("alice", False, "open", []), ("alice", True, "open", ["i150x1"]), ("bob", False, "open", ["i150x1"]),
                                                    ("alice", False, "doing", ["i150x1"])])
def test_a_ledger_pasted_by_the_sender_is_not_a_reservation(desk, fired, by, reserved, state, woken):
    """본문에 판 장부를 붙여 보내도 날짜로 뜨지 않는다. 이 콘솔에서 예약을 걸었거나, 내가 만든 이슈거나, 남이 일하다 넘긴(진행) 것이면 깨운다."""
    with teamschema.applying(desk, "t"):
        desk.execute("UPDATE issue SET body=?, created_login=?, state=? WHERE id=?", (LEDGER, by, state, REQ))
    assert pan_ledger.parse_ledger(LEDGER)[0].state == "기다림"
    if reserved:
        tracker.add_event(desk, pan_ledger.RESV_ON_EV, issue_id=REQ, detail="1:2026-12-01")
    batch.wake_waiting_pans("2026-12-08T08:00:00", conn=desk)
    assert fired == woken


@pytest.mark.parametrize("state", ["wait", "held"])
def test_a_request_still_on_its_way_is_not_my_own_issue(member, monkeypatch, state):
    """못 닿아 내 콘솔에 담긴 요청은 담당자의 것이다 — 내 쪽에서 저절로 시작하면 처리 주체 「클로드」가 함께 올라간다. 받은 요청도 아니다.
    이 창의 「새 이슈」와, 담당이 나인 올라갈 차례의 팀 이슈는 그대로 후보다."""
    team_fixture.FakeApi(monkeypatch)
    with LiveConsole() as c:
        assert _send(c, "/issues/new", [("to", "keeper"), ("text", "요청\n" + LEDGER)])[1]["team"] == "queued"
        member.execute("UPDATE team_pending SET state=?", (state,))
        member.commit()
        assert _picked(member) == ([], []) and steward.has_work(member) == (False, "볼 이슈 0건")
        assert _rows(member, "SELECT id FROM issue_task WHERE " + tracker.received_clause(member, "issue_task.id")) == []
        batch.wake_waiting_pans("2026-12-08T08:00:00", conn=member)  # 세션이 뜨면 `member` 의 대역이 시험을 깬다
        assert not any("판 깨움" in t for (t,) in _rows(member, "SELECT text FROM issue_log"))
        own = _send(c, "/issues/new", [("to", "new"), ("text", "창에서 만든 새 이슈")])[1]["issue"]
    mine = tracker.create(member, "내가 맡은 팀 이슈", size="S", projects=[tracker.project_get(member, "watchdog")["id"]], assignee="alice",
                          src=tracker.SCREEN_SEND_SRC)
    assert _picked(member) == ([own, mine], [own, mine])


def test_a_person_can_still_start_a_queued_request(member, monkeypatch):
    team_fixture.FakeApi(monkeypatch)
    with LiveConsole() as c:
        iid = _send(c, "/issues/new", TO)[1]["issue"]
        c.post(f"/issues/{iid}/owner", {"token": "tok", "owner": "claude"})
    assert [r["id"] for r in tracker.launch_queue(member, limit=None)] == [iid]


def test_sending_the_picture_again_does_not_attach_it_twice(conn, monkeypatch):
    """새 이슈에 그림만 다시 올리는 길 — 올라갔는데 답이 끊기면 창이 같은 그림을 또 보낸다. 첨부 카드로 올린 같은 이름은 종전대로 둘이다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    iid = tracker.create(conn, "새 이슈", size="S")
    with LiveConsole() as c:
        for more, n in (([("once", "1")], 1), ([("once", "1")], 1), ([], 2)):
            code, got = _send(c, f"/issues/{iid}/file", more, [("file", *PIC[0][1:])])[:2]
            assert (code, got["ok"], got["uploaded"]) == (200, True, [PIC[0][1]])
            assert len(tracker.files_for(conn, iid)) == n


def test_mark_status_tells_a_member_console(member):
    """마킹 메모 상자의 한 줄(판단 52) — 담당자가 따로 있는 콘솔에만 선다."""
    got = inbox.mark_status()
    assert {k: got[k] for k in ("group", "n", "keeper", "to")} == {"group": None, "n": 0, "keeper": True, "to": "keeper"}
    _pull(member, _keeper("alice"))
    got = inbox.mark_status()
    assert (got["to"], got["batch"]["state"], "keeper" in got) == ("inbox", "idle", False)


# ── 끝에서 끝 — 하위 프로세스로 띄운 시험 팀 서버 ─────────────────────────────

@pytest.fixture
def srv(tmp_path, monkeypatch):
    s = ServerProc(tmp_path)
    c = sqlite3.connect(s.db_path)
    c.execute("INSERT INTO project(key, name, state, brief, created, updated, team) VALUES('watchdog', '관제소', 'active', '', ?, ?, 1)",
              ("2026-12-05T10:00:00",) * 2)
    c.commit()
    c.close()
    console_site(tmp_path, monkeypatch, s)
    yield s
    s.close()


def _on_server(srv):
    db = srv.db()
    try:
        return (_rows(db, "SELECT id, title, assignee, created_login, owner, tags, src_kind, src_detail FROM issue"),
                _rows(db, "SELECT issue_id, name, bytes FROM issue_file"),
                _rows(db, "SELECT ip.issue_id, p.key FROM issue_project ip JOIN project p ON p.id=ip.project_id"))
    finally:
        db.close()


def test_real_server_takes_the_request_with_the_picture(srv, member):
    teamsync.set_setting(member, "team.epoch", srv.epoch)
    with LiveConsole() as c:
        r = _send(c, "/issues/new", TO, PIC)[1]
    assert (r["ok"], r["team"]) == (True, "sent")
    iid = r["issue"]
    assert _on_server(srv) == ([(iid, "목록이 안 보인다", "bob", "alice", "", "", "web", "화면 보내기")], [(iid, PIC[0][1], len(PIC[0][2]))],
                               [(iid, "watchdog")])


def test_queued_request_goes_up_whole_when_the_server_is_back(srv, member):
    teamsync.set_setting(member, "team.epoch", srv.epoch)
    srv.stop()
    with LiveConsole() as c:
        assert _send(c, "/issues/new", TO, PIC)[1]["team"] == "queued"
    srv.start()
    teamsync.mark_up(member)
    assert teampromote.auto_pending(member) == 1
    (issue,), files, projects = _on_server(srv)
    assert issue[1:] == ("목록이 안 보인다", "bob", "alice", "", "", "web", "화면 보내기")
    assert files == [(issue[0], PIC[0][1], len(PIC[0][2]))] and projects == [(issue[0], "watchdog")]
    with LiveConsole() as c:                                        # 올라간 뒤 같은 것을 또 보낸다 — 옛 번호가 아니라 올라간 이슈다
        r = _send(c, "/issues/new", TO, PIC)[1]
    assert (r["team"], r["issue"], len(_on_server(srv)[0]), len(_on_server(srv)[1])) == ("sent", issue[0], 1, 1)
    assert _picked(member) == ([], [])                              # 보낸 사람의 콘솔도, 같은 이슈를 받은 담당자의 콘솔도 안 고른다
    tracker.setting_set(member, "team.login", "bob")
    assert _picked(member) == ([], []) and steward.has_work(member)[0] is False
    assert _rows(member, "SELECT id FROM issue_task WHERE " + tracker.received_clause(member, "issue_task.id")) == [(issue[0],)]


def test_real_server_refuses_a_renamed_keeper(srv, member):
    teamsync.set_setting(member, "team.epoch", srv.epoch)
    _pull(member, _person("bobold"), _keeper("bobold"))
    with LiveConsole() as c:
        r = _send(c, "/issues/new", TO, PIC)[1]
    assert (r["ok"], r["team"]) == (False, "refused") and "bobold" in r["why"] and "관리자" in r["why"]
    assert _on_server(srv) == ([], [], []) and _rows(member, "SELECT * FROM team_pending") == []
    iid = r["issue"]                                                # 팀으로 올릴 길이 저절로도 화면에도 없다
    assert not teampromote.offer(member, iid) and "팀 조건" in teampromote.ask_refusal(member, iid)
    teamsync.run_cycle(member)
    assert teampromote.auto_pending(member) == 0 and _on_server(srv)[0] == [] and _rows(member, "SELECT * FROM team_pending") == []
