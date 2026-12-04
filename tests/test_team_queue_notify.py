"""팀 콘솔 P5 Task 14 — 팀 큐 알림 받는 사람(이슈 #1161, 하위 설계 4 의 7.4).

`team_queue._notify` 가 사건마다 받는 사람을 골라 `notify.emit_detail(…, to=[사람 id])` 로 넘기는지 잰다. 발송 층
(`notify.emit_detail`)은 갈아 끼워 부른 인자만 적는다 — 진짜 알림(ntfy·웹훅)은 한 건도 나가지 않는다.

사건 표가 코드의 부르는 자리를 다 덮는지도 잰다(`test_every_notify_call_site_event_is_in_the_table`) — 뒤에 새
사건을 부르면서 표에 안 넣으면 그 시험이 선다.
"""
import ast
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config  # noqa: E402
import notify  # noqa: E402
import people  # noqa: E402
import repos  # noqa: E402
import team_queue  # noqa: E402
import tracker  # noqa: E402

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = """\
schema = 1

[repo]
base = "develop"

[gate]
cmd = ["bin/t"]
marks = ["개인 게이트 : 초록"]
"""


@pytest.fixture
def c(monkeypatch):
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    conn = tracker.connect()
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def sent(monkeypatch):
    """발송 층을 갈아 낀다 — `emit_detail` 에 넘긴 (종류, 제목, 키워드)만 적는다."""
    calls = []

    def fake(kind, title, **kw):
        calls.append({"kind": kind, "title": title, **kw})
        return True, ""
    monkeypatch.setattr(notify, "emit_detail", fake)
    return calls


def _world(c):
    """제출자 alice, 이슈 담당 bob, 관리자 boss, 꺼진 관리자 gone, 공용 실행기 hub(관리자 hubby 의 것)."""
    alice = people.add(c, "alice")
    bob = people.add(c, "bob")
    boss = people.add(c, "boss", role="admin")
    gone = people.add(c, "gone", role="admin")
    people.set_disabled(c, gone, True)
    hubby = people.add(c, "hubby", role="admin")
    ea, _t = people.executor_new(c, alice, "pc")
    hub, _t = people.executor_new(c, hubby, "hub")
    c.execute("UPDATE executor SET unattended=1 WHERE id=?", (hub,))
    c.commit()
    repos.add(c, "r1", github="o/r1", base="develop")
    for eid in (ea, hub):
        repos.bind(c, "r1", eid, "/w/r1")
        repos.store_probe(c, eid, "r1", {"sha": "1" * 40, "text": MANIFEST})
    iid = tracker.create(c, "요청 이슈", size="S")
    c.execute("UPDATE issue SET owner_user=? WHERE id=?", (bob, iid))
    c.commit()
    rid = tracker.merge_req_create(c, iid, "feat/x", "초록", repo="r1", executor=ea, requested_by=alice)
    assert rid
    sid = team_queue.receive(c, executor_id=ea, user_id=alice, repo="r1", base="develop", head_sha="a" * 40,
                             src_origin_sha="b" * 40, commits=1, requests=[rid], trigger="manual",
                             bundle_name="s.bundle")
    return {"alice": alice, "bob": bob, "boss": boss, "hubby": hubby, "ea": ea, "hub": hub, "issue": iid,
            "sub": tracker.sub_get(c, sid)}


def _admins(c):
    return sorted(r["id"] for r in people.list_people(c, include_disabled=False) if people.is_admin(r))


# 사건 → 기대 받는 사람(하위 설계 4 의 7.4 표 + 뒤 태스크가 더한 셋, 룰링 T8c·T13a·T11a).
SUBMITTER, ADMINS, BOTH, REPO_PEOPLE = "submitter", "admins", "both", "repo_people"
EXPECTED = {
    "submitted": SUBMITTER, "landed": SUBMITTER, "failed_conflict": SUBMITTER, "failed_red": SUBMITTER,
    "regate": SUBMITTER, "reserved": SUBMITTER, "repair_launched": SUBMITTER,
    "reservation_released": SUBMITTER, "submit_too_big": SUBMITTER, "uncertain_cleared": SUBMITTER,
    "team_halted": ADMINS, "land_uncertain": ADMINS, "merge_executor_offline_waiting": ADMINS, "push_auth": ADMINS,
    "gate_uncertain_twice": BOTH,
    "after_failed": REPO_PEOPLE,
}


def _call(c, w, event):
    if event == "submit_too_big":                       # 제출 줄이 없다 — 실행기·시킨 사람으로 찾는다(T8c)
        team_queue._notify(c, event, None, executor=w["ea"], user=str(w["alice"]), repo="r1", commits=900,
                           bytes=60_000_000, text="묶음이 50MB 를 넘는다")
    elif event == "uncertain_cleared":                  # 개인 큐 몫 — 제출 줄이 없다, 그 일의 실행기 주인(T11a)
        team_queue._notify(c, event, None, executor=w["ea"], user=None, repo="r1", text="확인 불가를 풀었다")
    elif event == "after_failed":
        team_queue._notify(c, event, w["sub"], repo="r1", failed=[("deploy", "exit 1")], issues=[w["issue"]])
    else:
        team_queue._notify(c, event, w["sub"])


@pytest.mark.parametrize("event", sorted(EXPECTED))
def test_notify_event_recipients(c, sent, event):
    """사건마다 받는 사람 — 제출자·관리자·둘 다·그 저장소 사람과 관리자."""
    w = _world(c)
    _call(c, w, event)
    assert len(sent) == 1, sent
    got = sorted(sent[0]["to"])
    admins = _admins(c)
    want = {SUBMITTER: [w["alice"]], ADMINS: admins, BOTH: sorted({w["alice"], *admins}),
            REPO_PEOPLE: sorted({w["bob"], *admins})}[EXPECTED[event]]
    assert got == want, (event, got, want)
    assert sent[0]["kind"] in notify.KINDS and sent[0]["title"]
    assert sent[0]["conn"] is c


def test_table_covers_every_event_in_brief_and_rulings():
    assert set(team_queue.NOTIFY_EVENTS) == set(EXPECTED)


def test_submitter_falls_back_to_executor_owner(c, sent):
    """제출 줄에 시킨 사람이 없으면(주기 제출) 그 실행기 주인이 제출자다."""
    w = _world(c)
    c.execute("UPDATE merge_submission SET requested_by=NULL WHERE id=?", (w["sub"]["id"],))
    c.commit()
    team_queue._notify(c, "landed", tracker.sub_get(c, w["sub"]["id"]))
    assert sent[0]["to"] == [w["alice"]]
    sent.clear()
    team_queue._notify(c, "submit_too_big", None, executor=w["hub"], user="", repo="r1", commits=1, bytes=1,
                       text="x")
    assert sent[0]["to"] == [w["hubby"]]


def test_after_failed_without_issue_list_reads_submission_requests(c, sent):
    """확인 불가 갈래는 이슈 목록을 안 넘긴다 — 제출의 요청 이슈로 그 저장소 사람을 찾는다."""
    w = _world(c)
    team_queue._notify(c, "after_failed", w["sub"], why="uncertain", work=5)
    assert sorted(sent[0]["to"]) == sorted({w["bob"], *_admins(c)})
    sent.clear()
    team_queue._notify(c, "after_failed", None, why="uncertain", work=5)
    assert sorted(sent[0]["to"]) == _admins(c)


def test_repair_launch_notifies_submitter(c, sent, monkeypatch):
    """수리 세션 발사(7.4 「수리 세션 발사 → 제출자」) — 발사 일을 넣었을 때만 알린다."""
    import merge_worker
    w = _world(c)
    monkeypatch.setattr(merge_worker, "enqueue_repair_launch", lambda conn, **kw: (77, ""))
    assert team_queue.launch_submission_repair(c, w["sub"]["id"]) == 77
    assert [(s["title"].split(":")[0], s["to"]) for s in sent] == [("수리 세션 발사", [w["alice"]])]
    sent.clear()
    monkeypatch.setattr(merge_worker, "enqueue_repair_launch", lambda conn, **kw: (None, "이미 도는 발사"))
    assert team_queue.launch_submission_repair(c, w["sub"]["id"]) is None
    assert sent == []


def test_unknown_event_does_not_raise(c, sent, capsys):
    w = _world(c)
    team_queue._notify(c, "no_such_event", w["sub"])
    assert sent == [] and "no_such_event" in capsys.readouterr().err


def test_emit_failure_does_not_raise(c, monkeypatch):
    """알림 실패가 기록 몫(착지 기록·재개)을 막으면 안 된다."""
    w = _world(c)

    def boom(*a, **kw):
        raise RuntimeError("발송 층 고장")
    monkeypatch.setattr(notify, "emit_detail", boom)
    team_queue._notify(c, "landed", w["sub"])


def _call_site_events(tree):
    """`_notify(…)` 부르는 자리마다 사건 이름들. 둘째 인자가 글자면 그것, 이름이면 그 함수 안에서 그 이름에 넣은 글자들."""
    found = []
    funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]

    def owner(node):
        best = None
        for f in funcs:
            if f.lineno <= node.lineno <= (f.end_lineno or f.lineno) and (best is None or f.lineno > best.lineno):
                best = f
        return best

    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute))):
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
        if name != "_notify" or len(node.args) < 2 or not isinstance(node.args[0], ast.Name):
            continue
        arg = node.args[1]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
            found.append((node.lineno, {arg.value}))
            continue
        assert isinstance(arg, ast.Name), f"{node.lineno}: 사건 이름이 글자도 이름도 아니다"
        values = set()
        for sub in ast.walk(owner(node)):
            if not isinstance(sub, ast.Assign):
                continue
            for target in sub.targets:
                pairs = [(target, sub.value)]
                if isinstance(target, ast.Tuple) and isinstance(sub.value, ast.Tuple):
                    pairs = list(zip(target.elts, sub.value.elts))
                for t, v in pairs:
                    if isinstance(t, ast.Name) and t.id == arg.id and isinstance(v, ast.Constant):
                        values.add(v.value)
        assert values, f"{node.lineno}: 사건 이름 {arg.id} 에 넣은 글자를 못 찾았다"
        found.append((node.lineno, values))
    return found


def test_every_notify_call_site_event_is_in_the_table():
    """팀 큐 `_notify(conn, …)` 를 부르는 자리의 사건 이름이 모두 표에 있다 — 표 밖 사건은 아무에게도 안 간다."""
    with open(os.path.join(WD, "team_queue.py"), encoding="utf-8") as f:
        sites = _call_site_events(ast.parse(f.read()))
    assert len(sites) >= 14, sites                       # 지금 부르는 자리 수보다 적게 찾으면 그물이 샌다
    emitted = set().union(*(v for _l, v in sites))
    missing = {(line, e) for line, v in sites for e in v if e not in team_queue.NOTIFY_EVENTS}
    assert not missing, missing
    # 동적 자리(`record_land` 의 밀림)는 재게이트·예약 둘을 낸다
    assert {"regate", "reserved"} <= emitted


# ── 꺼진 머지 실행기를 기다리는 팀 일(룰링 T14a) ─────────────────────────────────────

BEAT = "2026-10-20T12:00:00"


def _offline_notes(sent):
    return [s for s in sent if s["title"].startswith("머지 실행기 꺼짐")]


def _beat(c, eid, at):
    c.execute("UPDATE executor SET last_beat=?, bye_at='' WHERE id=?", (at, eid))
    c.commit()


def test_offline_merge_executor_with_waiting_work_notifies_admins_once_per_episode(c, sent):
    """공용 실행기(머지 실행기 기본값)가 꺼졌고 준비 전 제출이 그것을 기다리면 관리자에게 한 번. 다음 검사는 같은 꺼짐이라
    다시 안 알리고, 맥박이 다시 왔다 또 꺼지면 또 한 번."""
    import executor_api
    w = _world(c)
    assert team_queue.merge_executor_waiting(c, w["hub"]) == ["r1"]
    _beat(c, w["hub"], BEAT)
    executor_api.sweep(c, now="2026-10-20T12:10:00")
    [note] = _offline_notes(sent)
    assert sorted(note["to"]) == _admins(c) and note["kind"] == "blocked" and "r1" in note["title"]
    executor_api.sweep(c, now="2026-10-20T12:11:00")
    assert len(_offline_notes(sent)) == 1
    _beat(c, w["hub"], "2026-10-20T12:20:00")                # 다시 붙었다 — 이 동안은 꺼짐이 아니다
    executor_api.sweep(c, now="2026-10-20T12:20:30")
    assert len(_offline_notes(sent)) == 1
    executor_api.sweep(c, now="2026-10-20T12:30:00")          # 또 꺼졌다 — 새 꺼짐
    assert len(_offline_notes(sent)) == 2


def test_offline_merge_executor_with_nothing_waiting_is_silent(c, sent):
    import executor_api
    w = _world(c)
    c.execute("UPDATE merge_submission SET state='canceled' WHERE id=?", (w["sub"]["id"],))
    c.commit()
    assert team_queue.merge_executor_waiting(c, w["hub"]) == []
    _beat(c, w["hub"], BEAT)
    executor_api.sweep(c, now="2026-10-20T12:10:00")
    assert _offline_notes(sent) == []


def test_online_merge_executor_with_waiting_work_is_silent(c, sent):
    import executor_api
    w = _world(c)
    _beat(c, w["hub"], BEAT)
    executor_api.sweep(c, now="2026-10-20T12:00:30")
    assert _offline_notes(sent) == []


def test_queued_team_lock_work_counts_as_waiting(c, sent):
    """제출 단계가 아니어도 그 머지 실행기 앞으로 줄 선 팀 락 일이 있으면 기다림이다(보류된 제출이라도)."""
    import work
    w = _world(c)
    c.execute("UPDATE merge_submission SET held_by=? WHERE id=?", (w["boss"], w["sub"]["id"]))
    c.commit()
    assert team_queue.merge_executor_waiting(c, w["hub"]) == []
    work.enqueue(c, "merge_after", {"repo": "r1", "base": "develop", "landed": [1], "tasks": []},
                 executor_id=w["hub"])
    assert team_queue.merge_executor_waiting(c, w["hub"]) == ["r1"]


def test_offline_merge_executor_already_noted_by_offline_check_is_not_doubled(c, sent):
    """공용 실행기의 꺼짐을 ①(실행기 꺼짐 알림, 관리자)이 이미 알렸으면 ⑨ 는 같은 꺼짐을 또 알리지 않는다."""
    import executor_api
    import work
    w = _world(c)
    work.enqueue(c, "merge_after", {"repo": "r1", "base": "develop", "landed": [1], "tasks": []},
                 executor_id=w["hub"])
    _beat(c, w["hub"], BEAT)
    executor_api.sweep(c, now="2026-10-20T12:10:00")
    assert [s["title"] for s in sent if s["title"].startswith("실행기 꺼짐")], sent
    assert _offline_notes(sent) == []
    executor_api.sweep(c, now="2026-10-20T12:11:00")
    assert _offline_notes(sent) == []
