"""API 구동기의 상자는 새 이슈를 등록만 한다(이슈 #20643).

상자의 요청(머리말 `X-Watchdog-Require-Driver: api`)을 진짜 콘솔 핸들러에 넣는다. 만든 이슈는 「사람이 띄울 판」과 구동기 표식을 달고
어느 자동 길로도 안 뜨며, 이미 있는 이슈를 바꾸거나 그 번호를 알려 주지 않는다. 상자가 아닌 요청은 지금과 같다."""
import re

import pytest

import batch
import defaults
import disposition
import driver
import issues
import launchgate
import secretary_ledger
import tracker
from test_driver_pin import HEAD, SCOPE, issue, logs, put, srv, tags, world  # noqa: F401 — 진짜 콘솔과 가짜 구동기

TITLE = "상자가 찾은 일"
ADDED = re.compile(r"[?&]added=(\d+)")


@pytest.fixture
def box(world, srv):
    """상자의 세션 `aaaa1111` 이 묶인 이슈 하나와, `issue-new` 가 보내는 꼴의 요청."""
    w = world
    w.srv = srv
    w.origin = issue(w.conn, "상자의 일", tags="repo:edge")
    head = {"X-Watchdog-Session": "aaaa1111", "X-Watchdog-Src": "cli:issue-new", **HEAD}

    def new(title=TITLE, *, boxed=True, **fields):
        import console
        import helpers
        import urllib.parse
        token = console._read_token()
        h = {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Token": token,
             **{k: v for k, v in head.items() if boxed or k != driver.REQUIRE_HEADER}}
        body = urllib.parse.urlencode({"token": token, "title": title, "size": "S", **fields}, doseq=True).encode()
        code, headers, out = helpers.relay_request(w.srv, "POST", "/issues/new", h, body)
        where = {k.lower(): v for k, v in dict(headers).items()}.get("location", "")
        hit = ADDED.search(where)
        return code, int(hit.group(1)) if hit else 0, out.decode()
    w.new = new
    return w


def test_box_registers_a_held_issue(box):
    code, iid, out = box.new()
    assert code == 302 and iid, out
    row = tracker.get(box.conn, iid)
    assert {tracker.NO_LAUNCH_TAG, "driver:api"} <= tags(box.conn, iid) and disposition.HOLD_TAG not in tags(box.conn, iid)
    assert row["owner"] == "" and row["from_id"] == box.origin and row["parent_id"] is None
    assert f"[위임 처분] 등록만 #{iid} 「{TITLE}」" in logs(box.conn, box.origin)
    assert disposition.count_today(box.conn, box.origin) == 1
    assert box.claude == [] and box.api.live() == []


def test_a_session_whose_issue_is_closed_can_still_leave_its_question(box):
    """닫힌 뒤에 물은 세션은 물음을 새 이슈의 본문에 남긴다(`ar_rules._register`)."""
    tracker.update(box.conn, box.origin, state="done")
    code, iid, out = box.new(body="물음과 보기")
    assert code == 302 and iid and tracker.get(box.conn, iid)["body"] == "물음과 보기", out


def test_without_the_box_nothing_changes(box):
    defaults.put(box.conn, "issue.owner", "claude")
    box.conn.commit()
    code, iid, out = box.new(boxed=False)
    assert code == 302 and iid, out
    assert not ({tracker.NO_LAUNCH_TAG, "driver:api"} & tags(box.conn, iid))
    assert disposition.count_today(box.conn) == 0


def test_box_owner_setting_does_not_hand_it_to_claude(box, monkeypatch):
    reread = []
    monkeypatch.setattr(issues, "_launch_reinterpret", lambda conn, row: reread.append(row["id"]))
    defaults.put(box.conn, "issue.owner", "claude")
    box.conn.commit()
    code, iid, out = box.new(to_claude="1", refine="1")
    assert code == 302 and tracker.get(box.conn, iid)["owner"] == "", out
    assert reread == []


@pytest.mark.parametrize("now", ["api", "claude"])
def test_no_automatic_path_launches_it(box, now):
    """자동 발사 문을 지나는 길 전부(`launchgate._SEES` 의 `hand` 밖)를 담당까지 클로드로 바꿔 민다."""
    _code, iid, _out = box.new()
    put(now)
    box.conn.execute("UPDATE issue SET owner='claude' WHERE id=?", (iid,))
    box.conn.commit()
    row = tracker.get(box.conn, iid)
    for by in launchgate._SEES:
        if by in ("hand", "answer"):
            continue
        assert launchgate.block(box.conn, row, by=by), by
        assert not issues._auto_launch(box.conn, iid, {"model": "opus"}, by=by).startswith("backgrounded"), by
    for tick in (batch.fill_launch_queue, batch.resume_on_slot, batch.resume_on_acct,
                 lambda: batch.wake_waiting_pans(conn=box.conn), lambda: batch.wake_cond_met(box.conn),
                 lambda: batch.retry_missed_wakes(box.conn)):
        tick()
    assert box.claude == [] and box.api.live() == []
    assert tracker.get(box.conn, iid)["state"] == "open"


@pytest.mark.parametrize("waiting", [False, True])
def test_answering_a_card_on_it_launches_nothing(box, waiting):
    """`answer` 길은 「사람이 띄울 판」을 안 본다. 한 번도 안 뜬 이슈라 이어 띄울 발사분이 없다."""
    _code, iid, _out = box.new()
    did = tracker.add_decision(box.conn, iid, title="표본 대조", body="", options=["맞았다", "틀렸다"])
    if waiting:
        tracker.add_issue_tag(box.conn, iid, tracker.WAIT_DECISION_TAG)
    code, out = box.person(f"/decisions/{did}/answer", {"opt": "1"})
    assert code in (200, 302, 303), out
    if waiting:     # 답이 재개까지 갔고, 이어 띄울 발사분이 없어 접혔다
        assert any(t.startswith("[결정 재개") for t in logs(box.conn, iid)), logs(box.conn, iid)
    assert box.claude == [] and box.api.live() == []


def test_same_title_is_not_told_apart_and_nothing_changes(box):
    other = tracker.create(box.conn, TITLE, size="M")
    before = dict(tracker.get(box.conn, other))
    n = box.conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    code, iid, out = box.new()
    assert code == 400 and not iid and disposition.BOX_SAME_TITLE in out, out
    assert f"#{other}" not in out
    assert dict(tracker.get(box.conn, other)) == before
    assert box.conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == n
    assert disposition.count_today(box.conn) == 0


def test_daily_cap_is_the_delegated_one(box):
    defaults.put(box.conn, "dispose.daily_cap", 1)
    box.conn.commit()
    assert box.new("첫째")[0] == 302
    code, iid, out = box.new("둘째")
    assert code == 400 and not iid and "상한" in out and "결정 카드" in out, out


@pytest.mark.parametrize("bad", ["wait:merge", "hold:x", "driver:claude", "from:rules", "repo:other", "ui,repo:other",
                                 tracker.COORD_TAG, secretary_ledger.TAG, secretary_ledger.TEMP_TAG, "위임대기", "ui," + tracker.PROMISE_TAG])
def test_tags_that_change_behaviour_are_refused(box, bad):
    code, iid, out = box.new(tags=bad)
    assert code == 400 and not iid and "상자에서 못 단다" in out, out


def test_own_repo_and_plain_tags_are_taken(box):
    code, iid, out = box.new(tags="ui,repo:edge")
    assert code == 302 and {"ui", "repo:edge"} <= tags(box.conn, iid), out


def test_reserved_words_are_the_modules_words():
    import connectstart
    import fieldstart
    import stalesweep
    assert {fieldstart.FIELD_TAG, stalesweep.TAG, disposition.AUDIT_TAG, connectstart.TAG, tracker.PROMISE_TAG} <= disposition.BOX_RESERVED_TAGS


def test_a_personal_session_does_not_send_text_to_the_team(box, monkeypatch):
    import teamsync
    monkeypatch.setattr(teamsync, "judge", lambda *a, **k: True)
    code, iid, out = box.new()
    assert code == 400 and not iid and "팀 서버" in out, out
    monkeypatch.setattr(tracker, "teamsync_for_issue", lambda conn, i: {"id": i} if i == box.origin else None)
    assert box.new()[0] == 302


def test_a_session_with_no_issue_is_refused(box):
    box.conn.execute("DELETE FROM issue_session")
    box.conn.commit()
    code, iid, out = box.new()
    assert code == 400 and not iid and "어느 이슈" in out, out


# ── `issue-dispose 등록만` ────────────────────────────────────────────────

F = {"title": "로그 줄 오타", "body": "재현", "why": "판 밖", "size": "S"}


@pytest.fixture
def boxed():
    driver.require("api")
    yield
    driver.require("")


def _register(conn, ob, **extra):
    return disposition.act(conn, "등록만", ob.iid, {**F, **extra}, ob.sid, agents=ob.agents, bin_="/wd/bin")


def test_boxed_register_is_held_for_a_person(conn, origin_bound, boxed):
    code, text = _register(conn, origin_bound)
    assert code == 200 and "사람이 띄운다" in text and "풀린다" not in text, text
    new = int(re.search(r"#(\d+)", text).group(1))
    got = tags(conn, new)
    assert {tracker.NO_LAUNCH_TAG, "driver:api", "repo:claude"} <= got and disposition.HOLD_TAG not in got
    assert disposition.release(conn, "2099-01-01T00:00:00") == []
    assert tracker.NO_LAUNCH_TAG in tags(conn, new) and disposition.count_today(conn, origin_bound.iid) == 1


def test_boxed_register_does_not_name_an_issue_it_does_not_own(conn, origin_bound, boxed):
    other = tracker.create(conn, F["title"], size="M")
    code, text = _register(conn, origin_bound)
    assert code == 409 and "같은 일" in text and f"#{other}" not in text, text
    assert not any(f"#{other}" in t for t in logs(conn, origin_bound.iid))


def test_boxed_register_does_not_send_text_to_the_team(conn, origin_bound, boxed, monkeypatch):
    import teamsync
    monkeypatch.setattr(teamsync, "judge", lambda *a, **k: True)
    n = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    code, text = _register(conn, origin_bound)
    assert code == 409 and "팀" in text, text
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == n


# ── `issue-followup` 이 새 번호를 따는 때 ─────────────────────────────────

def follow(w, iid, query="", boxed=True):
    w.boxed = boxed
    n = w.conn.execute("SELECT MAX(id) FROM issue").fetchone()[0]
    code, out = w.box(f"/issues/{iid}/handoff?title=%ED%9B%84%EC%86%8D&bg=aaaa1111{query}", raw="상자가 쓴 본문")
    new = w.conn.execute("SELECT MAX(id) FROM issue").fetchone()[0]
    return code, out, new if new != n else 0


@pytest.mark.parametrize("body, query", [("", ""), (SCOPE, "&outside=x"), (SCOPE, "&replace=x"), ("", "&launch=0"), ("", "&outside=x")])
def test_a_follow_up_with_a_new_number_is_only_registered(box, body, query):
    tracker.update(box.conn, box.origin, body=body)
    code, out, new = follow(box, box.origin, query)
    assert code == 200 and new and out.startswith(f"followup #{new} "), out
    assert "사람이 띄워야 뜬다" in out and "handoff-relay" in out and len(out.splitlines()) == 2       # 띄워 보지도 않는다
    assert {tracker.NO_LAUNCH_TAG, "driver:api", "repo:edge"} <= tags(box.conn, new)
    assert tracker.get(box.conn, new)["parent_id"] == box.origin and tracker.get(box.conn, new)["body"] == "상자가 쓴 본문"
    assert f"[위임 처분] 등록만 #{new} 「후속」" in logs(box.conn, box.origin) and disposition.count_today(box.conn, box.origin) == 1
    for by in launchgate._SEES:
        if by not in ("hand", "answer"):
            assert not issues._auto_launch(box.conn, new, {"model": "opus"}, by=by).startswith("backgrounded"), by
    tracker.update(box.conn, box.origin, state="done")         # 닫기 뒤의 다음 판도 안 뜬다
    batch.fill_launch_queue()
    assert box.claude == [] and box.api.live() == []


def test_a_next_round_of_the_same_issue_still_launches(box):
    tracker.update(box.conn, box.origin, body=SCOPE)
    code, out, new = follow(box, box.origin)
    assert code == 200 and not new and out.startswith(f"continue #{box.origin}"), out
    assert len(box.api.live()) == 1 and box.claude == [] and tracker.NO_LAUNCH_TAG not in tags(box.conn, box.origin)
    assert disposition.count_today(box.conn) == 0


def test_a_follow_up_outside_the_box_launches_as_before(box):
    code, out, new = follow(box, box.origin, boxed=False)
    assert code == 200 and new and "상자" not in out, out
    assert not ({tracker.NO_LAUNCH_TAG, "driver:api"} & tags(box.conn, new)) and disposition.count_today(box.conn) == 0
    assert len(box.api.live()) == 1


def test_a_follow_up_shares_the_daily_cap_and_the_team_rule(box, monkeypatch):
    import teamsync
    defaults.put(box.conn, "dispose.daily_cap", 1)
    box.conn.commit()
    with monkeypatch.context() as m:
        m.setattr(teamsync, "judge", lambda *a, **k: True)
        code, out, new = follow(box, box.origin)
        assert code == 409 and not new and "팀 서버" in out, out
    assert box.new()[0] == 302
    before = logs(box.conn, box.origin)
    code, out, new = follow(box, box.origin)
    assert code == 409 and not new and "상한" in out and logs(box.conn, box.origin) == before, out
