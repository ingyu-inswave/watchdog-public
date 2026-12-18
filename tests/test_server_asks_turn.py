"""팀원 요청(이슈 #20494 판 1 Task 3) — 보내기, 공 넘기기, 끝내기, 비밀값 검사.

보내기와 공 넘기기는 사람이 로그인한 화면에서 누른 것만 된다(연결 토큰 + `src.kind="web"`). 한 번의 보내기·넘기기는 트랜잭션 하나이고,
중간에 실패하면 이슈·결정·일지·요청에 아무것도 안 남고 초안과 파일은 그대로 쓸 수 있다. 사람은 alice(물은 사람), bob(받은 사람), carol 이다."""
import json
import re
import threading
import time
import urllib.parse

import pytest

import decisions
import pubgate
import team_fixture
import teamapply
import teamschema
import tracker

from server import api, askfile, asks, asks_api, asksecret, conntoken, db, journal
from server.app import ApiError
from server_ask_fixture import all_ask, make_ask, run      # noqa: F401
from server_api_fixture import op

WEB = {"kind": "web"}
SECRET = "ghp" + "_" + "Ab3" * 10                 # 조각을 이어 짓는다 — 커밋 마스킹과 발행 게이트가 이 파일을 안 건드리게
ITEMS = [{"kind": "fact", "title": "표가 있나?"}, {"kind": "person", "title": "지워도 되나?", "options": ["된다", "안 된다"]},
         {"kind": "fact", "title": "행 수는?"}]
TABLES = ("issue", "issue_decision", "issue_log", "team_change", "ask", "ask_file", "ask_draft", "op_seen")


def call(run, path, body, who="alice", token=None):
    code, _, out = run.api.call("POST", path, body, token=token or run.tokens[who])
    return code, out


def draft(run, who="alice", **body):
    """다 채운 요청 초안 → 초안. 칸은 `body` 로 바꾼다."""
    body = {"to": "bob", "title": "DB 확인 요청", "body": "select 1;", "repo": "edge", "items": ITEMS, **body}
    code, out = call(run, "/asks/drafts", {"op_id": op(), **body}, token=run.ask_tokens[who])
    assert code == 201, out
    return out["draft"]


def upload(run, did, name, data, days=1, who="alice"):
    q = urllib.parse.urlencode({"op_id": op(), "name": name, "days": days})
    code, _, out = run.api.call("POST", f"/asks/drafts/{did}/files?{q}", raw=data, ctype="application/octet-stream",
                                token=run.ask_tokens[who])
    assert code == 201, out
    return out["draft"]


def send(run, d, who="alice", **extra):
    return call(run, f"/asks/drafts/{d['id']}/send", {"op_id": op(), "rev": d["rev"], "src": WEB, **extra}, who)


def sent(run, **body):
    code, out = send(run, draft(run, **body))
    assert code == 201, out
    return out["ask"]


def turn(run, iid, action, who, **extra):
    return call(run, f"/asks/{iid}/turn", {"op_id": op(), "action": action, "src": WEB, **extra}, who)


def close(run, iid, who="alice", **kw):
    return call(run, f"/asks/{iid}/close", {"op_id": op()}, who, **kw)


ANSWERS = [{"seq": 1, "answer": "있다", "basis": "a.sql:3"}, {"seq": 2, "opt": 1}, {"seq": 3, "answer": "접근 권한이 없다", "unsure": True}]


def counts(run):
    return {t: run.conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABLES}


def issue(run, iid):
    return journal.issue_row(run.conn, iid)


def changes(run, after):
    return run.conn.execute("SELECT * FROM team_change WHERE seq>? ORDER BY seq", (after,)).fetchall()


def disable(run, login):
    run.conn.execute("UPDATE user SET disabled=1 WHERE github_login=?", (login,))
    run.conn.commit()


def put(run, iid, state):
    """요청을 그 상태로 바로 놓는다(앞 상태가 다른 경우의 시험)."""
    run.conn.execute("UPDATE ask SET state=? WHERE issue_id=?", (state, iid))
    run.conn.commit()


# ── 보내기 ────────────────────────────────────────────────────────────

def test_send_makes_issue_items_files_and_ask_row_in_one_tx(run):
    d = upload(run, draft(run, due_at="2030-01-02T17:00", visible="picked", viewers=["CAROL", "bob"])["id"], "a.sql", b"select 1;", days=7)
    head, t0 = journal.head(run.conn), int(time.time())
    code, out = send(run, d)
    assert code == 201, out
    ask = out["ask"]
    rows = changes(run, head)
    assert [(r["entity"], r["op"]) for r in rows] == [("issue", "create")] + [("decision", "create")] * 3 + [("ask", "create")]
    assert len({r["tx"] for r in rows}) == 1 and {r["issue_id"] for r in rows} == {ask["issue_id"]}
    assert [json.loads(r["data"])["default_opt"] for r in rows if r["entity"] == "decision"] == [None] * 3
    assert (ask["from"], ask["to"], ask["state"], ask["back_count"]) == ("alice", "bob", "waiting", 0)
    assert (ask["due_at"], ask["visible"], ask["viewers"], ask["repo"]) == ("2030-01-02T17:00:00", "picked", ["carol"], "edge")
    assert ask["items"] == [{"seq": 1, "kind": "fact", "round": 1}, {"seq": 2, "kind": "person", "round": 1}, {"seq": 3, "kind": "fact", "round": 1}]
    assert [q["options"] for q in ask["questions"]] == [[], ["된다", "안 된다"], []] and ask["notes"] == []
    row = issue(run, ask["issue_id"])
    assert {k: row[k] for k in ("kind", "size", "owner", "tags", "assignee", "created_login", "src_kind", "src_detail", "state")} == {
        "kind": "normal", "size": "S", "owner": "me", "tags": "repo:edge", "assignee": "bob", "created_login": "alice",
        "src_kind": "web", "src_detail": "팀원 요청", "state": "open"}
    f = run.conn.execute("SELECT * FROM ask_file").fetchone()
    assert (f["draft_id"], f["issue_id"]) == (None, ask["issue_id"])
    assert t0 + 7 * 86400 <= f["expires"] <= int(time.time()) + 7 * 86400 and ask["files"][0]["expires"] == f["expires"]
    assert json.loads(rows[-1]["data"])["files"] == ask["files"]
    assert run.api.get(f"/asks/{ask['issue_id']}/files/{f['id']}", who="carol")[2] == b"select 1;"
    assert counts(run)["ask_draft"] == 0


def test_send_failing_midway_leaves_nothing(run, monkeypatch):
    d = upload(run, draft(run)["id"], "a.sql", b"select 1;")
    before, real, n = counts(run), tracker.add_decision, []

    def boom(*a, **kw):
        n.append(1)
        if len(n) == 2:
            raise RuntimeError("둘째에서 멎음")
        return real(*a, **kw)

    monkeypatch.setattr(tracker, "add_decision", boom)
    body = {"op_id": op(), "rev": d["rev"], "src": WEB}
    assert call(run, f"/asks/drafts/{d['id']}/send", body)[0] == 500
    assert counts(run) == before
    assert run.api.get(f"/asks/drafts/{d['id']}", who="alice")[2]["draft"] == d
    assert run.api.get(f"/asks/drafts/{d['id']}/files/{d['files'][0]['id']}", who="alice")[2] == b"select 1;"
    monkeypatch.setattr(tracker, "add_decision", real)
    assert call(run, f"/asks/drafts/{d['id']}/send", body)[0] == 201            # 같은 op_id 로 다시 눌러도 나간다


def test_turn_failing_midway_leaves_nothing(run, monkeypatch):
    iid = sent(run)["issue_id"]
    call(run, f"/asks/{iid}/draft", {"op_id": op(), "answers": [ANSWERS[0]]}, "bob")
    before, view = counts(run), asks.view(run.conn, iid)
    monkeypatch.setattr(asks, "_move_issue", lambda *a: (_ for _ in ()).throw(RuntimeError("멎음")))
    assert turn(run, iid, "answer", "bob", answers=ANSWERS, rev=1)[0] == 500
    assert counts(run) == before and asks.view(run.conn, iid) == view


def test_send_twice_with_one_op_id_is_one_ask(run):
    d = draft(run)
    body = {"op_id": op(), "rev": d["rev"], "src": WEB}
    path = f"/asks/drafts/{d['id']}/send"
    code, first = call(run, path, body)
    n = counts(run)
    code2, again = call(run, path, body)
    assert (code, code2) == (201, 201) and again["replayed"] is True and again["ask"] == first["ask"] and counts(run) == n
    code, out = call(run, path, {**body, "rev": 99})
    assert (code, out["error"]) == (409, "op_conflict")
    assert call(run, path, {**body, "op_id": op()})[0] == 404                    # 새 op_id 면 없는 초안이다


def test_replay_comes_before_the_rules_and_the_state(run, monkeypatch):
    """재생은 비밀값 규칙이 사라졌거나, 상태가 바뀌었거나, 받은 사람이 꺼졌어도 처음 응답을 돌려준다."""
    d = draft(run)
    s_body, s_path = {"op_id": op(), "rev": d["rev"], "src": WEB}, f"/asks/drafts/{d['id']}/send"
    iid = call(run, s_path, s_body)[1]["ask"]["issue_id"]
    t_body = {"op_id": op(), "action": "ask_back", "text": "어느 DB?", "src": WEB}
    assert call(run, f"/asks/{iid}/turn", t_body, "bob")[0] == 200
    assert turn(run, iid, "withdraw", "alice")[0] == 200
    monkeypatch.setattr(pubgate, "scrub_module", lambda: (_ for _ in ()).throw(pubgate.ScrubMissing("없다")))
    disable(run, "carol")
    for path, body, who, code in ((s_path, s_body, "alice", 201), (f"/asks/{iid}/turn", t_body, "bob", 200)):
        got, out = call(run, path, body, who)
        assert got == code and out["replayed"] is True
    code, out = call(run, f"/asks/{iid}/turn", {**t_body, "text": "다른 글"}, "bob")
    assert (code, out["error"]) == (409, "op_conflict")


def test_ask_token_and_cli_src_cannot_send_or_turn(run, all_ask):
    d, before = draft(run), counts(run)
    send_body, turn_body = {"op_id": op(), "rev": d["rev"], "src": WEB}, {"op_id": op(), "action": "withdraw", "src": WEB}
    for path, body in ((f"/asks/drafts/{d['id']}/send", send_body), (f"/asks/{all_ask}/turn", turn_body)):
        code, out = call(run, path, body, token=run.ask_token)
        assert (code, out["error"]) == (403, "ask_only")
        for src in ({"kind": "cli"}, {"kind": "session"}, {"kind": "direct"}, None):
            code, out = call(run, path, {**body, "src": src})
            assert (code, out["error"]) == (403, "person_only"), src
    now = counts(run)
    assert now == before


def test_send_names_missing_fields(run):
    code, out = call(run, "/asks/drafts", {"op_id": op()})
    code, out = send(run, out["draft"])
    assert (code, out["error"], out["fields"]) == (422, "incomplete", ["to", "title", "repo", "items"])
    code, out = send(run, draft(run, items=[ITEMS[0], {"title": "갈래가 없다"}, {"kind": "fact", "title": " "}]))
    assert (code, out["error"], out["fields"], out["seqs"]) == (422, "incomplete", ["items"], [2, 3])
    assert counts(run)["issue"] == 0


def test_send_refuses_what_cannot_go(run):
    for body, error in (({"repo": "old"}, "unknown_repo"), ({"repo": "nope"}, "unknown_repo"), ({"to": "Alice"}, "to_self"),
                        ({"due_at": "내일"}, "bad_due"), ({"due_at": "2030-02-31T10:00"}, "bad_due"),
                        ({"visible": "picked", "viewers": ["nobody"]}, "unknown_person"),
                        ({"items": [{"kind": "person", "title": "되나?", "options": [" 현 상태 유지 — 둔다", "한다"]}]}, "bad_option")):
        code, out = send(run, draft(run, **body))
        assert (code, out["error"]) == (422, error), (body, out)
    assert counts(run)["issue"] == 0


def test_unknown_recipient_lists_people(run):
    disable(run, "carol")
    for who in ("nobody", "carol"):
        code, out = send(run, draft(run, to=who))
        assert (code, out["error"], out["fields"]) == (422, "unknown_person", ["to"])
        assert [p["login"] for p in out["people"]] == ["alice", "bob"]


def test_changed_draft_is_not_sent(run):
    d = draft(run)
    new = upload(run, d["id"], "a.txt", b"x")
    code, out = send(run, d)
    assert (code, out["error"], out["draft"]) == (409, "rev_changed", new) and counts(run)["issue"] == 0
    assert send(run, new)[0] == 201


def test_draft_changed_while_scanning_is_not_sent(run, monkeypatch):
    """훑는 사이(쓰기 잠금 밖) 초안이 바뀌면 훑지 않은 글이 나가지 않는다."""
    d, real, uid = draft(run), asksecret.hits, run.user_id("alice")

    def slow(parts):
        out = real(parts)
        with db.tx(conn := db.connect()):
            asks.draft_save(conn, uid, "request", {"body": "바뀐 글"}, by="agent", draft_id=d["id"], rev=d["rev"])
        conn.close()
        return out

    monkeypatch.setattr(asksecret, "hits", slow)
    code, out = send(run, d)
    assert (code, out["error"]) == (409, "rev_changed") and counts(run)["issue"] == 0


# ── 비밀값 ────────────────────────────────────────────────────────────

def test_secret_stops_send_and_hides_the_value(run, capsys):
    d = draft(run, body=f"첫 줄\n토큰 {SECRET}")
    before = counts(run)
    code, out = send(run, d)
    assert (code, out["error"]) == (422, "secret_found")
    assert out["hits"] == [{"where": "본문", "line": 2, "rule": "secret:github-token"}] and re.fullmatch(r"[0-9a-f]{64}", out["allow"])
    assert SECRET not in json.dumps(out) and counts(run) == before
    assert SECRET not in "".join(capsys.readouterr())


@pytest.mark.parametrize("body,where", [
    ({"title": f"제목 {SECRET}"}, "제목"),
    ({"items": [ITEMS[0], {"kind": "fact", "title": SECRET}]}, "물음 2"),
    ({"items": [{"kind": "person", "title": "고르기", "options": ["가", SECRET]}]}, "물음 1 보기 2")])
def test_every_text_of_a_request_is_scanned(run, body, where):
    code, out = send(run, draft(run, **body))
    assert (code, out["error"], [h["where"] for h in out["hits"]]) == (422, "secret_found", [where])
    assert SECRET not in json.dumps(out)


def test_allow_works_only_for_the_same_hits(run):
    d = draft(run, body=f"토큰 {SECRET}")
    allow = send(run, d)[1]["allow"]
    assert send(run, d, allow="0" * 64)[1]["error"] == "secret_found"
    code, out = call(run, "/asks/drafts", {"op_id": op(), "draft_id": d["id"], "rev": d["rev"], "body": f"토큰 {SECRET} {SECRET}"})
    d = out["draft"]
    code, out = send(run, d, allow=allow)                                        # 같은 줄에 하나가 더 걸려도 다시 막는다
    assert (code, out["error"]) == (422, "secret_found") and out["allow"] != allow
    assert send(run, d, allow=out["allow"])[0] == 201


def test_secret_in_a_text_file_is_found(run):
    d = draft(run)
    upload(run, d["id"], "그림.png", b"\x89PNG\r\n\x1a\n\0" + SECRET.encode())      # 글이 아닌 파일은 건너뛴다
    d = upload(run, d["id"], "a.sql", f"select 1;\n-- {SECRET}".encode())
    code, out = send(run, d)
    assert (code, out["error"]) == (422, "secret_found")
    assert out["hits"] == [{"where": "파일 a.sql", "line": 2, "rule": "secret:github-token"}]


def test_secret_in_a_file_name_is_found_and_not_echoed(run):
    d = upload(run, draft(run)["id"], f"{SECRET}.txt", SECRET.encode())
    code, out = send(run, d)
    assert [h["where"] for h in out["hits"]] == ["파일 이름 1", "파일 1"] and SECRET not in json.dumps(out)


def test_missing_rules_file_refuses_to_send(run, monkeypatch):
    d, iid = draft(run), make_ask(run)
    before = counts(run)
    monkeypatch.setattr(pubgate, "_SCRUB", [])
    monkeypatch.setattr(pubgate, "HERE", "/nonexistent")
    for code, out in (send(run, d), turn(run, iid, "ask_back", "bob", text="어느 DB?")):
        assert (code, out["error"]) == (503, "scrub_missing") and "/nonexistent" not in json.dumps(out)
    assert counts(run) == before
    assert turn(run, iid, "withdraw", "alice")[0] == 200                         # 나갈 글이 없으면 규칙이 없어도 된다


def test_a_file_without_a_body_is_not_sent(run):
    d = upload(run, draft(run)["id"], "a.txt", b"x")
    askfile.remove_body(d["files"][0]["id"])
    code, out = send(run, d)
    assert (code, out["error"], out["file"]) == (422, "file_missing", d["files"][0]["id"])


@pytest.mark.parametrize("state,who,action,extra,where", [
    ("waiting", "bob", "answer", {"answers": [{"seq": 1, "answer": SECRET}]}, "답 1"),
    ("waiting", "bob", "answer", {"answers": [{"seq": 1, "answer": "있다", "basis": SECRET}]}, "근거 1"),
    ("waiting", "bob", "ask_back", {"text": SECRET}, "글"), ("waiting", "bob", "decline", {"text": SECRET}, "글"),
    ("asked_back", "alice", "resend", {"text": SECRET}, "글"), ("waiting", "alice", "withdraw", {"text": SECRET}, "글"),
    ("answered", "alice", "ask_more", {"items": [{"kind": "fact", "title": SECRET}]}, "물음 1")])
def test_secret_in_every_turn_text(run, state, who, action, extra, where):
    iid = make_ask(run, state=state)
    before = counts(run)
    code, out = turn(run, iid, action, who, **extra)
    assert (code, out["error"], [h["where"] for h in out["hits"]]) == (422, "secret_found", [where])
    assert SECRET not in json.dumps(out) and counts(run) == before
    assert turn(run, iid, action, who, allow=out["allow"], **extra)[0] == 200


def test_too_many_hits_cannot_be_allowed(monkeypatch):
    monkeypatch.setattr(asksecret, "MAX_HITS", 2)
    found = asksecret.hits([("본문", "\n".join([SECRET] * 5))])
    assert len(found) == 3
    with pytest.raises(ApiError) as e:
        asks_api._scan([("본문", "\n".join([SECRET] * 5))], asksecret.allow_of(found))
    assert e.value.error == "secret_found" and e.value.extra["allow"] is None


# ── 공 넘기기 — 표의 줄마다 ───────────────────────────────────────────

def test_answer_stores_the_three_kinds_and_passes_the_ball(run):
    iid = sent(run)["issue_id"]
    code, out = call(run, f"/asks/{iid}/draft", {"op_id": op(), "answers": [ANSWERS[0]]}, "bob")
    head = journal.head(run.conn)
    code, out = turn(run, iid, "answer", "bob", answers=ANSWERS, rev=out["draft"]["rev"])
    assert code == 200, out
    assert [(q["state"], q["answer"], q["answer_opt"], q["answered_login"]) for q in out["ask"]["questions"]] == [
        ("answered", "있다\n근거: a.sql:3", None, "bob"), ("answered", "된다", 1, "bob"),
        ("answered", "확인 못 함 — 접근 권한이 없다", None, "bob")]
    assert out["ask"]["state"] == "answered" and issue(run, iid)["assignee"] == "alice" and issue(run, iid)["state"] == "open"
    assert [(r["entity"], r["op"]) for r in changes(run, head)] == [("decision", "answer")] * 3 + [("issue", "update"), ("ask", "update")]
    assert counts(run)["ask_draft"] == 0


def test_answer_needs_every_open_question(run):
    iid = sent(run)["issue_id"]
    before = counts(run)
    bad = [([ANSWERS[0]], "incomplete", [2, 3]), ([*ANSWERS[:2], {"seq": 3, "unsure": True}], "incomplete", [3]),
           ([ANSWERS[0], {"seq": 2, "opt": 3}, ANSWERS[2]], "bad_answer", [2]),                # 3번은 안 보이는 「현 상태 유지」다
           ([ANSWERS[0], {"seq": 2, "opt": 9}, ANSWERS[2]], "bad_answer", [2]),
           ([ANSWERS[0], {"seq": 2, "answer": "모름", "unsure": True}, ANSWERS[2]], "bad_answer", [2])]
    for answers, error, seqs in bad:
        code, out = turn(run, iid, "answer", "bob", answers=answers)
        assert (code, out["error"], out["seqs"]) == (422, error, seqs)
    assert turn(run, iid, "answer", "bob", answers=[{"seq": 9, "answer": "x"}])[1]["error"] == "unknown_seq"
    assert counts(run) == before
    code, out = turn(run, iid, "answer", "bob", answers=[ANSWERS[0], {"seq": 2, "opt": 2, "answer": "월말까지"}, ANSWERS[2]])
    assert (out["ask"]["questions"][1]["answer"], out["ask"]["questions"][1]["answer_opt"]) == ("안 된다 — 월말까지", 2)


def test_answer_rev_must_match_an_existing_draft(run):
    iid = sent(run)["issue_id"]
    d = call(run, f"/asks/{iid}/draft", {"op_id": op(), "answers": [ANSWERS[0]]}, "bob")[1]["draft"]
    for rev in ({}, {"rev": d["rev"] + 1}):
        code, out = turn(run, iid, "answer", "bob", answers=ANSWERS, **rev)
        assert (code, out["error"], out["draft"]) == (409, "rev_changed", d)
    assert asks.ask_of(run.conn, iid)["state"] == "waiting"


def test_ask_back_and_resend(run):
    iid = sent(run)["issue_id"]
    code, out = turn(run, iid, "ask_back", "bob", text="어느 DB?")
    assert (code, out["ask"]["state"], out["ask"]["back_count"], issue(run, iid)["assignee"]) == (200, "asked_back", 1, "alice")
    code, out = turn(run, iid, "resend", "alice", text="운영 DB")
    assert (code, out["ask"]["state"], out["ask"]["back_count"], issue(run, iid)["assignee"]) == (200, "waiting", 1, "bob")
    assert [(n["by"], n["kind"], n["text"]) for n in out["ask"]["notes"]] == [("bob", "ask_back", "어느 DB?"), ("alice", "resend", "운영 DB")]
    assert [x["text"] for x in reversed(tracker.logs(run.conn, iid))] == ["[되묻기] 어느 DB?", "[보탬] 운영 DB"]
    assert all(q["state"] == "open" for q in out["ask"]["questions"])


def test_ask_more_opens_a_new_round_and_keeps_old_answers(run):
    iid = sent(run)["issue_id"]
    old = turn(run, iid, "answer", "bob", answers=ANSWERS)[1]["ask"]["questions"]
    code, out = turn(run, iid, "ask_more", "alice", items=[{"kind": "fact", "title": "색인은?"}])
    ask = out["ask"]
    assert (code, ask["state"], ask["back_count"], issue(run, iid)["assignee"]) == (200, "waiting", 1, "bob")
    assert ask["items"][-1] == {"seq": 4, "kind": "fact", "round": 2} and ask["questions"][:3] == old and ask["questions"][3]["state"] == "open"
    assert journal.decision_row(run.conn, run.conn.execute("SELECT MAX(id) FROM issue_decision").fetchone()[0])["default_opt"] is None
    code, out = turn(run, iid, "answer", "bob", answers=[{"seq": 1, "answer": "고침"}, {"seq": 4, "answer": "있다"}])
    assert (code, out["error"], out["seqs"]) == (422, "closed_item", [1])
    code, out = turn(run, iid, "answer", "bob", answers=[{"seq": 4, "answer": "있다"}])
    assert code == 200 and out["ask"]["questions"][:3] == old
    for items, error in (([], "incomplete"), ([{"kind": "fact", "title": "?"}] * 9, "too_many_items")):
        assert turn(run, iid, "ask_more", "alice", items=items)[1]["error"] == error


def test_decline_then_close(run):
    iid = sent(run)["issue_id"]
    code, out = turn(run, iid, "decline", "bob", text="권한이 없다")
    assert (code, out["ask"]["state"], issue(run, iid)["assignee"], issue(run, iid)["state"]) == (200, "declined", "alice", "open")
    assert {q["state"] for q in out["ask"]["questions"]} == {"dropped"} and out["ask"]["notes"][0]["kind"] == "decline"
    code, out = close(run, iid, token=run.ask_token)                              # 끝내기는 요청 토큰으로도 된다
    row = issue(run, iid)
    assert (code, out["ask"]["state"], row["state"], row["end_kind"], row["closed_login"]) == (200, "closed", "done", "완료", "alice")


def test_close_replays_after_the_ask_is_closed(run):
    iid, body = make_ask(run, state="answered"), {"op_id": op()}
    code, first = call(run, f"/asks/{iid}/close", body)
    again = call(run, f"/asks/{iid}/close", body)[1]
    assert code == 200 and again["replayed"] is True and again["ask"] == first["ask"]
    assert close(run, iid)[1]["error"] == "bad_state"


@pytest.mark.parametrize("state,text,log", [("waiting", "", "[거둠]"), ("asked_back", "됐다", "[거둠] 됐다")])
def test_withdraw_drops_open_questions_and_ends_the_issue(run, state, text, log):
    iid = make_ask(run, state=state)
    code, out = turn(run, iid, "withdraw", "alice", text=text)
    row = issue(run, iid)
    assert (code, out["ask"]["state"], row["state"], row["end_kind"], row["assignee"]) == (200, "closed", "done", "절단", "alice")
    assert {q["state"] for q in out["ask"]["questions"]} == {"dropped"} and tracker.logs(run.conn, iid)[0]["text"] == log


GOOD = {"answer": {"answers": [{"seq": 1, "answer": "있다"}]}, "ask_back": {"text": "?"}, "resend": {"text": "!"},
        "ask_more": {"items": [ITEMS[0]]}, "decline": {"text": "못 한다"}, "withdraw": {}, "close": {}}


@pytest.mark.parametrize("action", sorted(GOOD))
def test_every_action_wants_its_state_and_its_person(run, action):
    role, states, _, _ = asks.TURNS[action]
    right, other = ("bob", "alice") if role == "to" else ("alice", "bob")

    def act(iid, who):
        return close(run, iid, who) if action == "close" else turn(run, iid, action, who, **GOOD[action])

    for state in ("waiting", "asked_back", "answered", "declined", "closed"):
        iid = make_ask(run, state=state)
        before = counts(run)
        for who in (other, "carol"):
            code, out = act(iid, who)
            assert (code, out["error"]) == (403, "not_yours"), (state, who)
        assert counts(run) == before
        code, out = act(iid, right)
        if state in states:
            assert code == 200, (state, out)
        else:
            assert (code, out["error"], out["ask"]["state"]) == (409, "bad_state", state) and counts(run) == before


def test_every_action_names_what_is_missing_or_not_its_own(run, all_ask):
    for action in ("ask_back", "decline"):
        code, out = turn(run, all_ask, action, "bob", text="  ")
        assert (code, out["error"], out["fields"]) == (422, "incomplete", ["text"])
    for action in ("close", "x", None):
        assert turn(run, all_ask, action, "alice")[0] == 400
    code, out = turn(run, all_ask, "answer", "bob", answers=[{"seq": 1, "answer": "있다"}], text="덧붙임")
    assert (code, out["error"], out["fields"]) == (400, "bad_request", ["text"])          # 쓴 글을 말없이 버리지 않는다


def test_third_ask_back_ok_fourth_refused(run):
    iid = sent(run, items=[ITEMS[0]])["issue_id"]
    for n in (1, 2):
        assert turn(run, iid, "ask_back", "bob", text="?")[1]["ask"]["back_count"] == n
        assert turn(run, iid, "resend", "alice", text="!")[0] == 200
    assert turn(run, iid, "answer", "bob", answers=[{"seq": 1, "answer": "있다"}])[0] == 200
    assert turn(run, iid, "ask_more", "alice", items=[ITEMS[0]])[1]["ask"]["back_count"] == 3      # 다시 묻기도 함께 센다
    code, out = turn(run, iid, "ask_back", "bob", text="?")
    assert (code, out["error"]) == (409, "back_limit")
    assert turn(run, iid, "answer", "bob", answers=[{"seq": 2, "answer": "있다"}])[0] == 200
    assert turn(run, iid, "ask_more", "alice", items=[ITEMS[0]])[1]["error"] == "back_limit"


def test_two_people_pressing_at_once_only_one_wins(run, monkeypatch):
    """둘 다 잠금 밖 검사를 지난 뒤 함께 쓴다 — 상태는 트랜잭션 안에서 다시 재므로 하나만 이긴다."""
    iid, gate, real = make_ask(run), threading.Barrier(2, timeout=10), api.run_write

    def together(*a):
        gate.wait()
        return real(*a)

    monkeypatch.setattr(api, "run_write", together)
    got = {}
    ts = [threading.Thread(target=lambda w=w, a=a, k=k: got.__setitem__(w, turn(run, iid, a, w, **k)))
          for w, a, k in (("bob", "ask_back", {"text": "?"}), ("alice", "withdraw", {"text": "됐다"}))]
    [t.start() for t in ts], [t.join() for t in ts]
    # 거두기는 되물음 뒤에도 된다 — 거두기가 먼저면 되묻기가 지고, 나중이면 둘 다 선다
    assert got["alice"][0] == 200 and (got["bob"][0] == 200 or got["bob"][1]["error"] == "bad_state")
    assert asks.ask_of(run.conn, iid)["state"] == "closed"
    iid = make_ask(run)
    ts = [threading.Thread(target=lambda a=a, k=k: got.__setitem__(a, turn(run, iid, a, "bob", **k)))
          for a, k in (("answer", GOOD["answer"]), ("decline", GOOD["decline"]))]
    [t.start() for t in ts], [t.join() for t in ts]
    assert sorted((got["answer"][0], got["decline"][0])) == [200, 409]
    assert run.conn.execute("SELECT COUNT(*) FROM team_change WHERE entity='ask' AND op='update' AND issue_id=?", (iid,)).fetchone()[0] == 1


# ── 꺼진 사람 ─────────────────────────────────────────────────────────

def test_disabled_partner_still_lets_the_other_close(run):
    waiting, answered, back = make_ask(run, visible="pair"), make_ask(run, state="answered"), make_ask(run, state="asked_back")
    disable(run, "bob")
    assert run.api.get(f"/asks/{waiting}", who="alice")[0] == 200
    for iid, action, extra in ((answered, "ask_more", GOOD["ask_more"]), (back, "resend", GOOD["resend"])):
        code, out = turn(run, iid, action, "alice", **extra)                      # 꺼진 사람에게 공을 넘기지 않는다
        assert (code, out["error"]) == (422, "unknown_person") and "bob" not in [p["login"] for p in out["people"]]
    assert turn(run, waiting, "withdraw", "alice")[0] == 200 and turn(run, back, "withdraw", "alice")[0] == 200
    assert close(run, answered)[0] == 200


def test_recipient_can_answer_a_disabled_asker(run):
    iid = make_ask(run, visible="pair")
    disable(run, "alice")
    assert run.api.get(f"/asks/{iid}", who="bob")[0] == 200
    code, out = turn(run, iid, "answer", "bob", **GOOD["answer"])
    assert (code, out["ask"]["state"], issue(run, iid)["assignee"]) == (200, "answered", "alice")


def test_recipient_closes_when_the_asker_is_disabled_and_only_then(run):
    """물은 사람이 꺼졌으면 받은 사람이 끝낸다(계획 Review Focus). 켜져 있으면 끝내기는 물은 사람 몫 그대로다."""
    declined, answered, waiting = make_ask(run, state="declined"), make_ask(run, state="answered"), make_ask(run, visible="pair")
    for i in (declined, answered):
        code, out = close(run, i, "bob")                                        # 물은 사람이 켜져 있다
        assert (code, out["error"]) == (403, "not_yours")
    disable(run, "alice")
    code, out = close(run, declined, "bob")
    assert code == 200 and out["ask"]["state"] == "closed" and issue(run, declined)["state"] == "done"
    assert issue(run, declined)["closed_login"] == "bob"
    assert close(run, answered, "bob")[0] == 200
    code, out = turn(run, waiting, "withdraw", "bob")                           # 거두기는 늘 물은 사람 몫이다
    assert (code, out["error"]) == (403, "not_yours")
    assert close(run, waiting, "bob")[0] == 409                                 # 받은 사람이어도 상태가 아직 안 맞다


# ── 못 보는 번호는 없는 번호다 ────────────────────────────────────────

ASK_ROUTES = [(m, rx.pattern[len(api.API):]) for m, rx, _ in api._table() if rx.pattern.startswith(api.API + "/asks/")]


def _reply(res):
    return res[0], res[2].get("error"), res[2].get("message")


@pytest.mark.parametrize("method,pat", [r for r in ASK_ROUTES if "(" in r[1]])
def test_every_numbered_ask_route_answers_hidden_like_missing(run, method, pat):
    """라우트 표의 모든 `/asks/<번호>…` 와 `/asks/drafts/<초안>…` — 못 보는 요청과 남의 초안은 없는 번호와 같은 코드·오류·글이다."""
    iid = make_ask(run, visible="pair", files=1)
    fid = run.conn.execute("SELECT id FROM ask_file").fetchone()[0]
    d = upload(run, draft(run)["id"], "a.txt", b"x")
    real = (d["id"], d["files"][0]["id"]) if pat.startswith("/asks/drafts/") else (iid, fid)
    before = counts(run)

    def go(nums, body, token):
        nums = iter(nums)
        path = re.sub(r"\(\\d\+\)", lambda m: str(next(nums)), pat)
        if path.endswith("/files"):                                              # 올리기는 날 본문이다
            path += f"?op_id={op()}&name=a.txt"
        return run.api.call(method, path, body, token=token)

    bodies = [None] if method == "GET" else [
        None, {"bad": 1}, {"op_id": "!"}, {"op_id": op()}, {"op_id": op(), "rev": 1, "src": WEB},
        {"op_id": op(), "action": "withdraw", "src": WEB}, {"op_id": op(), "answers": []}]
    for token in (run.tokens["carol"], run.ask_tokens["carol"]):
        for body in bodies:
            hid, gone = go(real, body, token), go((999999, 999999), body, token)
            assert _reply(hid) == _reply(gone), (method, pat, body)
            person_only = token == run.ask_tokens["carol"] and pat.endswith(("/send", "/turn"))
            assert hid[0] == (403 if person_only else 404), (method, pat, body, hid[2])
    assert counts(run) == before


def test_route_table_really_lists_the_new_endpoints():
    assert {("POST", r"/asks/drafts/(\d+)/send"), ("POST", r"/asks/(\d+)/turn"), ("POST", r"/asks/(\d+)/close")} <= set(ASK_ROUTES)


def test_general_write_is_still_refused_after_send(run):
    iid = sent(run)["issue_id"]
    for sub in ("", "/logs", "/decisions", "/decisions/1", "/decisions/1/answer"):
        code, out = call(run, f"/issues/{iid}{sub}", {"op_id": op()})
        assert (code, out["error"]) == (409, "use_ask")


# ── 포털이 바로 부르는 길 ─────────────────────────────────────────────

def test_portal_style_caller_without_a_request(run):
    """쿠키 세션으로 지은 `Caller` 와 `req=None` 으로 바로 부른다 — 같은 `op_id`·`raw` 면 재생한다."""
    d = draft(run)
    who = api.Caller(run.user_id("alice"), "alice", "Alice", 0, "", "", "")
    conn = db.connect()
    try:
        ctx, o = api.Ctx(conn, None, who), op()
        first = asks_api.do_send(ctx, d["id"], {"op_id": o, "rev": d["rev"], "src": WEB}, b"form=1")
        again = asks_api.do_send(ctx, d["id"], {"op_id": o, "rev": d["rev"], "src": WEB}, b"form=1")
        a, b = json.loads(first.body), json.loads(again.body)
        assert (first.code, again.code) == (201, 201) and b["replayed"] and a["ask"] == b["ask"]
        iid = a["ask"]["issue_id"]
        assert asks_api.do_turn(ctx, iid, {"op_id": op(), "action": "withdraw", "src": WEB}, b"w").code == 200
        with pytest.raises(ApiError) as e:
            asks_api.do_close(ctx, iid, {"op_id": op()}, b"c")
        assert e.value.error == "bad_state"
        who.scope = conntoken.ASK
        with pytest.raises(ApiError) as e:
            asks_api.do_turn(ctx, iid, {"op_id": op(), "action": "withdraw", "src": WEB}, b"w")
        assert e.value.error == "ask_only"
    finally:
        conn.close()


def test_files_are_for_request_drafts_only(run):
    iid = sent(run)["issue_id"]
    d = call(run, f"/asks/{iid}/draft", {"op_id": op(), "answers": [ANSWERS[0]]}, "bob")[1]["draft"]
    code, _, out = run.api.call("POST", f"/asks/drafts/{d['id']}/files?op_id={op()}&name=a.txt", raw=b"x",
                                ctype="application/octet-stream", token=run.ask_tokens["bob"])
    assert (code, out["error"]) == (422, "request_only")


# ── 옛 관제소 ─────────────────────────────────────────────────────────

def _joined(me):
    c = tracker.connect(":memory:")
    team_fixture.joined(c)
    return c, teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me=me, after=[], seen=None)


@pytest.fixture
def old_console(monkeypatch):
    """판 2 전 관제소 — `teamapply.apply` 가 `ask` 개체를 몰라 「모르는 개체는 건너뛴다」 갈래로 지나갔다(bd750e09 의 `apply`). 지금 코드는
    `apply_ask` 로 사본을 쓰고 `ask_turn` 을 쌓으니, 옛 관제소를 흉내 내려면 그 갈래를 걷는다. 나머지 개체(이슈·결정·로그) 갈래는 판 2 가
    바꾸지 않았다(알림 막기는 커밋 뒤 `run_after` 몫이고, 이 시험은 그 앞 `ctx.after` 만 잰다)."""
    monkeypatch.setattr(teamapply, "apply_ask", lambda *a, **k: None)


def test_old_console_skips_the_ask_entity(old_console):
    c, ctx = _joined("alice")
    try:
        with teamschema.applying(c, "t"):
            teamapply.apply(c, {"seq": 1, "tx": 1, "at": "", "by": "bob", "via": "web", "entity": "ask", "op": "create", "id": "7",
                                "issue_id": 7, "fields": [], "data": {"issue_id": 7, "state": "waiting"}}, ctx)
        assert ctx.after == []
        assert c.execute("SELECT COUNT(*) FROM team_ask").fetchone()[0] == 0
    finally:
        c.close()


def test_old_consoles_do_nothing_wrong_with_an_ask(run, old_console):
    """일지를 옛 관제소 둘(alice·bob)의 사본에 그대로 넣는다 — 세션을 깨우거나 띄우는 일(`resume`·`merged`)은 한 번도 안 쌓이고, 저절로 정해질
    물음도, 대기 표식도 없다. 알림은 공을 받은 쪽만 받고, 보내기 때만 물음마다 하나가 더 울린다(관제소 판에서 하나로 줄인다)."""
    consoles, cursor = {w: _joined(w) for w in ("alice", "bob")}, [journal.head(run.conn)]

    def after():
        out = {}
        rows = [journal.change(r) for r in changes(run, cursor[0])]
        cursor[0] = journal.head(run.conn)
        for who, (c, ctx) in consoles.items():
            ctx.after.clear()
            with teamschema.applying(c, "t"):
                for ch in rows:
                    teamapply.apply(c, ch, ctx)
            c.commit()
            out[who] = [a[0] for a in ctx.after]
            assert not [d for d in tracker.decisions(c, iid[0]) if decisions.auto_confirmable(d)]
            assert tracker.get(c, iid[0])["tags"] == "repo:edge"
        return out

    iid = [sent(run)["issue_id"]]
    assert after() == {"alice": [], "bob": ["notify"] + ["notify_decision"] * 3}
    for action, who, extra, want in (
            ("ask_back", "bob", {"text": "?"}, {"alice": ["notify"], "bob": []}),
            ("resend", "alice", {"text": "!"}, {"alice": [], "bob": ["notify"]}),
            ("answer", "bob", {"answers": ANSWERS}, {"alice": ["notify"], "bob": []}),
            ("ask_more", "alice", {"items": [ITEMS[0]]}, {"alice": [], "bob": ["notify"]}),
            ("decline", "bob", {"text": "못 한다"}, {"alice": ["notify"], "bob": []})):
        assert turn(run, iid[0], action, who, **extra)[0] == 200
        assert after() == want, action
    assert close(run, iid[0])[0] == 200 and after() == {"alice": [], "bob": []}
    for c, _ in consoles.values():
        assert tracker.get(c, iid[0])["state"] == "done" and not tracker.decisions(c, iid[0], state="open")
        c.close()
