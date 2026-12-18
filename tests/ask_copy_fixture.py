"""팀원 요청 사본 시험 도우미(이슈 #20494 판 2 Task 3) — 서버가 한 번 보내기로 내는 일지 줄 묶음(이슈·결정·`ask`)을 지어 사본에 넣는다.

`test_askcopy_sync.ask_change` 의 꼴을 그대로 쓰고, 콘솔 DB 는 `team_fixture.joined` 로 합류시킨다. 플러그인 시험도 이 모듈을 쓴다
(핵심 `tests/` 를 `sys.path` 에 얹고 import)."""
import datetime
import team_fixture
import teamapply
import teampull
import teamschema
import tracker
from test_askcopy_sync import ask_change

TS = "%Y-%m-%dT%H:%M:%S"
NOW = datetime.datetime.now().strftime(TS)


def at(minutes=0, days=0):
    """지금에서 상대로 잰 시각 글 — 절대 날짜를 픽스처에 적지 않는다."""
    return (datetime.datetime.now().replace(microsecond=0) + datetime.timedelta(minutes=minutes, days=days)).strftime(TS)


def today_at(hhmm="17:00"):
    return datetime.date.today().isoformat() + f"T{hhmm}:00"


def console(login):
    """`login` 으로 합류한 콘솔 DB 연결(시험 DB 격리는 루트 conftest) — 사람마다 연결 하나씩 갖는 시험은 `path` 로 따로 연다."""
    c = tracker.connect()
    team_fixture.joined(c, login=login)
    return c


def console_at(path, login):
    c = tracker.connect(str(path))
    team_fixture.joined(c, login=login)
    return c


def issue_data(iid, *, assignee, created_login="alice", title=None, **kw):
    base = {"id": iid, "title": title or f"요청 {iid}", "body": "", "state": "open", "prio": "normal", "kind": "normal",
            "size": "S", "tags": "", "due": None, "end_kind": "", "owner": "", "launch_model": "", "launch_effort": "",
            "parent_id": None, "assignee": assignee, "created_login": created_login, "closed_login": "", "created": NOW,
            "updated": NOW, "done_at": None, "src_kind": "web", "src_detail": "", "sync_seq": 1}
    return base | kw


def decision_data(did, iid, seq, **kw):
    base = {"id": did, "issue_id": iid, "seq": seq, "log_id": None, "title": f"물음 {seq}", "body": "본문",
            "options": [], "default_opt": None, "default_note": "", "step": "", "state": "open", "answer": "",
            "answer_opt": None, "answered_at": None, "answered_by": None, "answered_login": "", "created": NOW,
            "carried_from": None, "carried_to": None}
    return base | kw


def _ch(entity, op, data, by, *, fields=()):
    rid = data.get("id", data.get("issue_id"))
    return {"seq": 1, "tx": 1, "at": NOW, "by": by, "via": "web", "entity": entity, "op": op, "id": str(rid),
            "issue_id": data.get("issue_id", data.get("id") if entity == "issue" else None), "fields": list(fields), "data": data}


def send_changes(iid, frm, to, questions, *, due=None, order="issue_first", did0=None, items=None, **ask_kw):
    """보내기 한 번이 일지에 내는 줄들 — 이슈 하나(담당은 받은 사람), 물음마다 결정 하나, `ask` 하나. `order` 는 `ask_first` 면 `ask` 줄이 앞에 온다."""
    did0 = did0 or iid * 10
    its = items if items is not None else [{"seq": k + 1, "kind": "fact", "round": 1} for k in range(questions)]
    issue = _ch("issue", "create", issue_data(iid, assignee=to, created_login=frm), frm)
    decs = [_ch("decision", "create", decision_data(did0 + k, iid, k + 1), frm) for k in range(questions)]
    ask = ask_change(iid, "create", frm=frm, to=to, items=its, due_at=due or "", **ask_kw)
    return [ask, issue, *decs] if order == "ask_first" else [issue, *decs, ask]


def page(changes, nxt=10):
    return {"after": 0, "next": nxt, "head": nxt, "more": False, "changes": changes}


def send_page(iid, frm, to, questions, **kw):
    return page(send_changes(iid, frm, to, questions, **kw))


def turn_page(iid, by, to_state, *, frm="alice", to="bob", turned_at, items=None, due=None, assignee=None):
    """공이 넘어가는 한 번 — 이슈 담당을 바꾸는 줄과 `ask` 갱신 줄."""
    holder = assignee or (to if to_state == "waiting" else frm)
    its = items if items is not None else [{"seq": 1, "kind": "fact", "round": 1}]
    issue = _ch("issue", "update", issue_data(iid, assignee=holder, created_login=frm), by, fields=["assignee"])
    ask = ask_change(iid, "update", frm=frm, to=to, state=to_state, items=its, due_at=due or "", turned_at=turned_at)
    ask["by"] = by
    return page([issue, ask])


def pull_page(conn, body):
    """한 페이지를 받아 넣고 커밋 뒤 할 일까지 돈다(`teampull._page`) — 서버는 가짜다."""
    import pytest
    with pytest.MonkeyPatch.context() as mp:
        team_fixture.FakeApi(mp).on("GET", "/changes", 200, body)
        return teampull._page(conn, 0)


def apply_changes(conn, changes, me):
    """커밋 뒤 할 일 없이 사본에만 넣는다(숫자 시험용)."""
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me=me, after=[])
    with teamschema.applying(conn, "test"):
        for c in changes:
            teamapply.apply(conn, c, ctx)
    return ctx


def set_state(conn, iid, state, *, turned_at):
    conn.execute("UPDATE team_ask SET state=?, turned_at=? WHERE issue_id=?", (state, turned_at, iid))
    conn.commit()
