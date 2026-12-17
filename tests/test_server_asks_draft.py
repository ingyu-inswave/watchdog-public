"""팀원 요청(이슈 #20494 판 1 Task 2) — 초안과 파일.

초안은 일지에 안 실리고 쓴 사람만 읽는다. 요청 토큰과 연결 토큰은 둘 다 `by="agent"` 로 쓰고, 사람(`by="person"`)은 포털(Task 4)이
`asks.draft_save` 를 바로 불러 쓴다. 파일은 서버 폴더(`ask-files/<행 번호>`)에 두고, 보여 주는 형식은 정해 둔 표로 가른다."""
import json
import os
import time
import urllib.parse

import pytest

import issue_file

from server import api, askfile, asks, conntoken, db, journal, people_srv
from server.app import ApiError
from server_ask_fixture import all_ask, make_ask, picked_ask, run, pair_ask      # noqa: F401
from server_api_fixture import op

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 20
SENT = [{"seq": 1, "kind": "fact", "round": 1}, {"seq": 2, "kind": "person", "round": 1}]


@pytest.fixture
def ask(run):
    """alice → bob, 둘만 본다, 물음 둘(사실 1, 사람 2), 답을 기다린다."""
    iid = make_ask(run, visible="pair")
    with db.tx(run.conn):
        run.conn.execute("UPDATE ask SET items=? WHERE issue_id=?", (json.dumps(SENT), iid))
    return iid


def _tok(run, who):
    return run.ask_tokens[who]


def save(run, who="alice", token="ask", **body):
    """요청 초안 올리기 → (코드, 머리, 본문). 기본은 요청 토큰으로."""
    t = _tok(run, who) if token == "ask" else run.tokens[who]
    return run.api.call("POST", "/asks/drafts", {"op_id": op(), **body}, token=t)


def answer(run, iid, answers, who="bob", **extra):
    return run.api.call("POST", f"/asks/{iid}/draft", {"op_id": op(), "answers": answers, **extra}, token=_tok(run, who))


def rows(run, table):
    return run.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def disk():
    d = askfile.files_dir()
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def upload(run, did, name="a.txt", data=b"hello", days=None, who="alice", **kw):
    q = f"?op_id={op()}&name={urllib.parse.quote(name)}" + (f"&days={days}" if days else "")
    return run.api.call("POST", f"/asks/drafts/{did}/files{q}", raw=data, ctype="application/octet-stream",
                        token=_tok(run, who), **kw)


# ── 초안 ──────────────────────────────────────────────────────────────

def test_draft_writes_no_journal_row_and_others_get_404(run):
    head = journal.head(run.conn)
    code, _, out = save(run, title="DB 확인", to="bob")
    assert code == 201 and out["draft"]["rev"] == 1 and out["draft"]["by"] == "agent"
    assert journal.head(run.conn) == head
    did = out["draft"]["id"]
    assert run.api.get(f"/asks/drafts/{did}", token=_tok(run, "alice"))[0] == 200
    hid = run.api.get(f"/asks/drafts/{did}", token=_tok(run, "bob"))
    gone = run.api.get("/asks/drafts/999999", token=_tok(run, "bob"))
    assert (hid[0], hid[2]["error"], hid[2]["message"]) == (gone[0], gone[2]["error"], gone[2]["message"]) == (404, "not_found", "없는 초안이다")
    assert run.api.get("/asks/drafts", token=_tok(run, "bob"))[2]["drafts"] == []
    assert [d["id"] for d in run.api.get("/asks/drafts", token=_tok(run, "alice"))[2]["drafts"]] == [did]
    assert run.api.post(f"/asks/drafts/{did}/drop", {}, token=_tok(run, "bob"))[0] == 404


def test_connection_token_writes_the_same_drafts(run):
    code, _, out = save(run, token="conn", title="연결 토큰")
    assert code == 201 and out["draft"]["by"] == "agent"
    assert run.api.get(f"/asks/drafts/{out['draft']['id']}", token=_tok(run, "alice"))[0] == 200


def test_machine_style_and_unknown_keys_and_bad_values_are_400(run):
    for body in ({"nope": 1}, {"title": 3}, {"visible": "secret"}, {"viewers": "bob"}, {"items": "x"},
                 {"items": [{"kind": "fact", "bogus": 1}]}, {"items": [{"kind": "wish"}]}, {"items": [3]},
                 {"items": [{"options": "ab"}]}):
        code, _, out = save(run, **body)
        assert (code, out["error"]) == (400, "bad_request"), body
    assert rows(run, "ask_draft") == 0


def test_item_with_default_is_rejected(run):
    code, _, out = save(run, items=[{"kind": "fact", "title": "있나?", "options": ["예", "아니오"], "default_opt": 1}])
    assert (code, out["error"]) == (400, "bad_request") and out["fields"] == ["default_opt"]
    assert rows(run, "ask_draft") == 0


def test_more_than_eight_items_is_422_and_missing_fields_are_fine(run):
    code, _, out = save(run, items=[{"kind": "fact"}] * 9)
    assert (code, out["error"]) == (422, "too_many_items")
    code, _, out = save(run, items=[{}] * 8)
    assert code == 201 and out["draft"]["body"]["title"] == ""


def test_stale_rev_is_409_with_the_current_draft(run):
    _, _, out = save(run, title="하나")
    did = out["draft"]["id"]
    code, _, out2 = save(run, draft_id=did, rev=1, title="둘")
    assert code == 200 and out2["draft"]["rev"] == 2
    code, _, out3 = save(run, draft_id=did, rev=1, title="셋")
    assert (code, out3["error"]) == (409, "rev_changed") and out3["draft"]["rev"] == 2
    assert out3["draft"]["body"]["title"] == "둘"
    code, _, out4 = save(run, draft_id=did, title="rev 없음")
    assert (code, out4["error"]) == (400, "bad_request") and out4["fields"] == ["rev"]


def test_other_peoples_draft_id_is_404_for_a_save(run):
    _, _, out = save(run, title="alice 것")
    code, _, o = save(run, who="bob", draft_id=out["draft"]["id"], rev=1, title="가로채기")
    assert (code, o["error"]) == (404, "not_found")


def test_same_op_id_makes_one_draft(run):
    body = {"op_id": "same-1", "title": "한 번만"}
    a = run.api.call("POST", "/asks/drafts", body, token=_tok(run, "alice"))
    b = run.api.call("POST", "/asks/drafts", body, token=_tok(run, "alice"))
    assert a[0] == 201 and b[0] == 201 and b[2]["replayed"] is True and "replayed" not in a[2]
    assert b[2]["draft"]["id"] == a[2]["draft"]["id"] and rows(run, "ask_draft") == 1
    c = run.api.call("POST", "/asks/drafts", {**body, "title": "다른 글"}, token=_tok(run, "alice"))
    assert (c[0], c[2]["error"]) == (409, "op_conflict")


def test_json_endpoints_recheck_one_mebibyte_on_the_big_prefix_row(run):
    code, _, out = save(run, body="x" * (2 * 1024 * 1024))
    assert (code, out["error"]) == (413, "too_large") and out["limit"] == 1024 * 1024


# ── 답 초안 ───────────────────────────────────────────────────────────

def test_agent_cannot_draft_a_person_item(run, ask):
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "있다"}, {"seq": 2, "answer": "사람 몫"}])
    assert (code, out["error"]) == (422, "person_item") and out["seqs"] == [2]
    assert rows(run, "ask_draft") == 0
    head = journal.head(run.conn)
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "있다", "opt": 1, "unsure": False, "basis": "SELECT 1"}])
    assert journal.head(run.conn) == head                                           # 답 초안도 일지에 안 싣는다
    assert code == 201 and out["draft"]["kind"] == "answer" and out["draft"]["issue_id"] == ask
    assert out["draft"]["body"]["answers"][0]["basis"] == "SELECT 1"


def test_agent_redraft_keeps_person_answers(run, ask):
    _, _, first = answer(run, ask, [{"seq": 1, "answer": "첫 답"}])
    bob = run.user_id("bob")
    with db.tx(run.conn):
        saved = asks.draft_save(run.conn, bob, "answer", {"answers": [{"seq": 1, "answer": "첫 답"},
                                                                      {"seq": 2, "answer": "사람이 쓴 답"}]},
                                by="person", issue_id=ask, rev=first["draft"]["rev"])
    assert saved["by"] == "person" and saved["rev"] == 2
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "바뀐 답"}], rev=saved["rev"])
    assert code == 200 and out["draft"]["id"] == saved["id"] and out["draft"]["rev"] == 3
    got = {a["seq"]: a["answer"] for a in out["draft"]["body"]["answers"]}
    assert got == {1: "바뀐 답", 2: "사람이 쓴 답"} and rows(run, "ask_draft") == 1
    # 읽은 rev 로 올리면 사람이 그사이 고친 글을 덮지 않는다
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "덮기"}], rev=1)
    assert (code, out["error"]) == (409, "rev_changed") and out["draft"]["rev"] == 3


def _ai(draft):
    return {a["seq"]: a.get("ai", False) for a in draft["body"]["answers"]}


def test_agent_cannot_pass_its_text_off_as_a_person(run, ask):
    """`ai`(Claude 가 쓴 줄)는 서버가 정한다 — 읽은 초안을 그대로 되올릴 수 있게 온 값은 받되 쓰지 않는다."""
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "Claude 답", "ai": False}])
    assert code == 201 and _ai(out["draft"]) == {1: True}
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "Claude 답 둘", "ai": "사람"}], rev=1)
    assert code == 200 and _ai(out["draft"]) == {1: True}
    assert _ai(run.api.get(f"/asks/drafts/{out['draft']['id']}", token=_tok(run, "bob"))[2]["draft"]) == {1: True}
    assert answer(run, ask, out["draft"]["body"]["answers"], rev=2)[0] == 200


def _person(run, ask, answers, rev=None):
    with db.tx(run.conn):
        return asks.draft_save(run.conn, run.user_id("bob"), "answer", {"answers": answers}, by="person", issue_id=ask, rev=rev)


@pytest.mark.parametrize("change,kept", [
    ({}, True), ({"answer": "한 줄\n두 줄"}, True), ({"opt": None}, True),      # 폼이 줄바꿈을 모으고, 보기 없는 물음의 번호는 폼에 없다
    ({"answer": "한 줄"}, False), ({"basis": "다른 근거"}, False), ({"unsure": True}, False)])
def test_person_save_keeps_ai_only_on_unchanged_rows(run, ask, change, kept):
    row = {"seq": 1, "answer": "한 줄\r\n두 줄", "opt": 1, "unsure": False, "basis": "a.sql:3"}
    assert answer(run, ask, [row])[0] == 201
    saved = _person(run, ask, [{**row, **change}, {"seq": 2, "answer": "사람 답", "ai": True}], rev=1)
    assert _ai(saved) == {1: kept, 2: False}                                # 온 `ai` 는 사람의 저장에서도 안 쓴다


def test_answer_draft_only_for_the_recipient_while_waiting(run, ask):
    assert answer(run, ask, [{"seq": 1, "answer": "x"}], who="alice")[0] == 403          # 물은 사람은 읽기만 한다
    assert answer(run, ask, [{"seq": 1, "answer": "x"}], who="carol")[0:3:2] == answer(run, 999999, [{"seq": 1}], who="carol")[0:3:2]
    all_id = make_ask(run, visible="all")
    code, _, out = answer(run, all_id, [{"seq": 1, "answer": "x"}], who="carol")        # 보이지만 받은 사람이 아니다
    assert (code, out["error"]) == (403, "not_recipient")
    assert answer(run, ask, [{"seq": 9, "answer": "x"}])[2]["error"] == "unknown_seq"
    assert answer(run, ask, [{"answer": "x"}])[2]["error"] == "bad_request"
    assert answer(run, ask, [{"seq": 1, "x": 1}])[2]["error"] == "bad_request"
    assert answer(run, ask, [{"seq": 1, "opt": 0}])[2]["error"] == "bad_request"
    assert answer(run, ask, [{"seq": 1}, {"seq": 1}])[2]["error"] == "bad_request"
    with db.tx(run.conn):
        run.conn.execute("UPDATE ask SET state='answered' WHERE issue_id=?", (ask,))
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "늦음"}])
    assert (code, out["error"]) == (409, "not_waiting")
    assert rows(run, "ask_draft") == 0


def test_agent_reupload_without_rev_does_not_overwrite_a_portal_edit(run, ask):
    _, _, first = answer(run, ask, [{"seq": 1, "answer": "에이전트 답"}])
    with db.tx(run.conn):
        asks.draft_save(run.conn, run.user_id("bob"), "answer", {"answers": [{"seq": 1, "answer": "사람이 고친 사실 답"}]},
                        by="person", issue_id=ask, rev=first["draft"]["rev"])
    before = run.api.get(f"/asks/drafts/{first['draft']['id']}", token=_tok(run, "bob"))[2]["draft"]
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "덮어쓰기"}])
    assert (code, out["error"]) == (409, "rev_changed") and out["draft"] == before
    now = run.api.get(f"/asks/drafts/{first['draft']['id']}", token=_tok(run, "bob"))[2]["draft"]
    assert now == before and now["body"]["answers"][0]["answer"] == "사람이 고친 사실 답" and now["rev"] == 2


def test_untouched_agent_draft_still_needs_the_rev_to_change(run, ask):
    _, _, first = answer(run, ask, [{"seq": 1, "answer": "처음"}])
    code, _, out = answer(run, ask, [{"seq": 1, "answer": "둘째"}])
    assert (code, out["error"]) == (409, "rev_changed") and out["draft"]["rev"] == 1
    assert answer(run, ask, [{"seq": 1, "answer": "둘째"}], rev=first["draft"]["rev"])[0] == 200


def test_answer_drafts_do_not_count_toward_the_request_draft_cap(run, ask, monkeypatch):
    monkeypatch.setattr(asks, "MAX_DRAFTS", 1)
    assert save(run, "bob", title="하나")[0] == 201
    assert (save(run, "bob", title="둘")[0], save(run, "bob", title="둘")[2]["error"]) == (422, "too_many_drafts")
    assert answer(run, ask, [{"seq": 1, "answer": "답"}])[0] == 201          # 요청 초안이 가득 차도 답 초안은 쓴다


def test_drop_replay_returns_the_minimal_response_but_a_new_op_id_is_404(run):
    did = save(run)[2]["draft"]["id"]
    o = op()
    code, _, first = run.api.call("POST", f"/asks/drafts/{did}/drop", {"op_id": o}, token=_tok(run, "alice"))
    assert code == 200 and not first.get("replayed")
    code, _, again = run.api.call("POST", f"/asks/drafts/{did}/drop", {"op_id": o}, token=_tok(run, "alice"))
    assert code == 200 and again["replayed"] is True
    assert again["draft"] == {"id": did, "rev": first["draft"]["rev"]}       # 버린 초안의 글은 `op_seen` 에 안 남는다 — 번호와 rev 만
    code, _, other = run.api.call("POST", f"/asks/drafts/{did}/drop", {"op_id": op()}, token=_tok(run, "alice"))
    assert (code, other["error"]) == (404, "not_found")


def test_sweep_keeps_a_draft_edited_between_the_read_and_the_delete(run, monkeypatch):
    from types import SimpleNamespace
    did = save(run)[2]["draft"]["id"]
    now = int(time.time())
    old = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - 31 * 86400))
    with db.tx(run.conn):
        run.conn.execute("UPDATE ask_draft SET updated=? WHERE id=?", (old, did))

    def racing_tx(conn, *a, **k):
        with db.tx(conn):      # 읽은 뒤 지우기 전에 다른 쓰기가 고친다
            conn.execute("UPDATE ask_draft SET updated=? WHERE id=?", (time.strftime("%Y-%m-%dT%H:%M:%S"), did))
        return db.tx(conn, *a, **k)
    monkeypatch.setattr(askfile, "db", SimpleNamespace(tx=racing_tx))
    askfile.sweep(run.conn, now)
    assert rows(run, "ask_draft") == 1


# ── 읽기 ──────────────────────────────────────────────────────────────

def test_asks_list_and_one_ask_follow_who_can_see(run, ask, all_ask):
    box_in = run.api.get("/asks?box=in", token=_tok(run, "bob"))[2]
    assert sorted(a["issue_id"] for a in box_in["asks"]) == sorted([ask, all_ask])
    assert box_in["me"]["login"] == "bob" and {p["login"] for p in box_in["people"]} == {"alice", "bob", "carol"}
    assert [r["key"] for r in box_in["repos"]] == ["edge"]
    assert [a["issue_id"] for a in run.api.get("/asks?box=out", token=_tok(run, "alice"))[2]["asks"]] == [ask, all_ask]
    assert [a["issue_id"] for a in run.api.get("/asks?box=in", token=_tok(run, "carol"))[2]["asks"]] == []
    assert run.api.get("/asks?box=zz", token=_tok(run, "bob"))[0] == 400
    one = run.api.get(f"/asks/{ask}", token=_tok(run, "bob"))[2]
    assert one["ask"]["state"] == "waiting" and one["ask"]["title"] and [q["seq"] for q in one["ask"]["questions"]] == [1]
    assert "현 상태 유지" not in json.dumps(one["ask"]["questions"], ensure_ascii=False)
    hid = run.api.get(f"/asks/{ask}", token=_tok(run, "carol"))
    gone = run.api.get("/asks/999999", token=_tok(run, "carol"))
    assert (hid[0], hid[2]["error"], hid[2]["message"]) == (gone[0], gone[2]["error"], gone[2]["message"]) == (404, "not_found", "없는 요청이다")
    assert run.api.get(f"/asks/{all_ask}", token=_tok(run, "carol"))[0] == 200
    assert ask not in {a["issue_id"] for a in run.api.get("/asks?box=out", token=_tok(run, "carol"))[2]["asks"]}


# ── 파일 ──────────────────────────────────────────────────────────────

def test_file_add_bumps_the_draft_rev(run):
    did = save(run, title="파일")[2]["draft"]["id"]
    head = journal.head(run.conn)
    code, _, out = upload(run, did, "보고서.txt", "내용".encode(), days=30)
    assert code == 201 and out["file"]["name"] == "보고서.txt" and out["file"]["days"] == 30 and out["draft"]["rev"] == 2
    assert journal.head(run.conn) == head                                           # 파일 올리기는 일지에 안 싣는다
    fid = out["file"]["id"]
    assert disk() == [str(fid)]
    st = os.stat(os.path.join(askfile.files_dir(), str(fid)))
    assert oct(st.st_mode & 0o777) == "0o600" and oct(os.stat(askfile.files_dir()).st_mode & 0o777) == "0o700"
    got = run.api.get(f"/asks/drafts/{did}/files/{fid}", token=_tok(run, "alice"))
    assert got[0] == 200 and got[2] == "내용".encode() and got[1]["Content-Type"].startswith("text/plain")
    assert run.api.get(f"/asks/drafts/{did}", token=_tok(run, "alice"))[2]["draft"]["files"][0]["id"] == fid
    assert run.api.get(f"/asks/drafts/{did}/files/{fid}", token=_tok(run, "bob"))[0] == 404
    assert upload(run, did, who="bob")[0] == 404
    assert upload(run, did, days=3)[2]["error"] == "bad_request"
    assert upload(run, did, data=b"")[2]["error"] == "bad_request"
    code, _, out = run.api.post(f"/asks/drafts/{did}/files/{fid}/drop", {}, token=_tok(run, "alice"))
    assert code == 200 and out["draft"]["rev"] == 3 and out["draft"]["files"] == [] and disk() == [] and rows(run, "ask_file") == 0
    assert journal.head(run.conn) == head


def test_default_days_is_seven_and_op_id_replays_one_file(run):
    did = save(run)[2]["draft"]["id"]
    q = f"?op_id=up-1&name=a.txt"
    a = run.api.call("POST", f"/asks/drafts/{did}/files{q}", raw=b"x", ctype="application/octet-stream", token=_tok(run, "alice"))
    b = run.api.call("POST", f"/asks/drafts/{did}/files{q}", raw=b"x", ctype="application/octet-stream", token=_tok(run, "alice"))
    assert a[2]["file"]["days"] == 7 and b[2]["replayed"] is True and rows(run, "ask_file") == 1 and len(disk()) == 1
    assert run.api.call("POST", f"/asks/drafts/{did}/files?op_id={op()}&name=a", raw=b"x", ctype="text/plain",
                        token=_tok(run, "alice"))[0] == 415


def _declared_length(run, path, n):
    """머리에 `Content-Length: n` 만 적고 본문은 안 보낸다 — 서버가 본문을 읽기 전에 413 으로 거절하는지 잰다."""
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", run.api.port, timeout=10)
    try:
        c.putrequest("POST", "/api/v1" + path)
        for k, v in (("Authorization", f"Bearer {_tok(run, 'alice')}"), ("Content-Type", "application/octet-stream"),
                     ("Content-Length", str(n))):
            c.putheader(k, v)
        c.endheaders()
        r = c.getresponse()
        return r.status, json.loads(r.read())
    finally:
        c.close()


def test_eleventh_file_and_21mb_are_refused(run):
    did = save(run)[2]["draft"]["id"]
    for n in range(10):
        assert upload(run, did, f"f{n}.txt", b"x")[0] == 201
    code, _, out = upload(run, did, "f10.txt", b"x")
    assert (code, out["error"]) == (422, "too_many_files") and len(disk()) == 10
    did2 = save(run)[2]["draft"]["id"]
    code, out = _declared_length(run, f"/asks/drafts/{did2}/files?op_id={op()}&name=big.bin", 21 * 1024 * 1024)
    assert (code, out["error"]) == (413, "too_large") and out["limit"] == askfile.MAX_BYTES == 20 * 1024 * 1024
    code, _, out = upload(run, did2, "ok.bin", b"\0" * (20 * 1024 * 1024))
    assert code == 201 and len(disk()) == 11


def test_rolled_back_transaction_leaves_no_file_on_disk(run):
    did = save(run)[2]["draft"]["id"]
    owner = run.user_id("alice")
    seen = rows(run, "op_seen")

    def work(cleanup, after):
        askfile.add(run.conn, owner, did, "a.txt", b"data", 7, cleanup=cleanup)
        assert len(disk()) == 1
        raise ApiError(500, "boom", "중간에 실패")

    ctx = type("C", (), {"conn": run.conn, "who": type("W", (), {"user_id": owner})(),
                         "req": type("R", (), {"method": "POST", "path": "/api/v1/x"})()})()
    from server import asks_api
    with pytest.raises(ApiError):
        asks_api.run_draft(ctx, op(), b"k", work)
    assert disk() == [] and rows(run, "ask_file") == 0 and rows(run, "op_seen") == seen


def test_dropping_a_draft_removes_its_file_bodies_after_commit(run):
    did = save(run)[2]["draft"]["id"]
    upload(run, did)
    upload(run, did, "b.txt")
    assert len(disk()) == 2
    head = journal.head(run.conn)
    code, _, out = run.api.post(f"/asks/drafts/{did}/drop", {}, token=_tok(run, "alice"))
    assert code == 200 and disk() == [] and rows(run, "ask_file") == 0 and rows(run, "ask_draft") == 0
    assert journal.head(run.conn) == head                                           # 초안 버리기도 일지에 안 싣는다


def _sent_file(run, iid, data="본문".encode(), *, expires):
    fid = run.conn.execute("SELECT id FROM ask_file WHERE issue_id=? ORDER BY id", (iid,)).fetchone()["id"]
    askfile.write_body(fid, data)
    with db.tx(run.conn):
        run.conn.execute("UPDATE ask_file SET expires=?, bytes=? WHERE id=?", (expires, len(data), fid))
    return fid


def test_expired_file_is_410_and_body_goes_on_next_write(run):
    iid = make_ask(run, visible="all", files=1)
    fid = _sent_file(run, iid, expires=int(time.time()) - 5)
    code, _, out = run.api.get(f"/asks/{iid}/files/{fid}", token=_tok(run, "carol"))
    assert (code, out["error"]) == (410, "file_expired") and disk() == [str(fid)]
    save(run, title="다음 쓰기")
    assert disk() == []
    code, _, out = run.api.get(f"/asks/{iid}/files/{fid}", token=_tok(run, "carol"))
    assert (code, out["error"]) == (410, "file_expired")
    files = run.api.get(f"/asks/{iid}", token=_tok(run, "carol"))[2]["ask"]["files"]
    assert [(f["id"], f["name"]) for f in files] == [(fid, "f0.txt")]            # 행과 이름은 남는다


def test_missing_body_is_not_the_same_answer_as_expired(run):
    iid = make_ask(run, visible="all", files=1)
    fid = run.conn.execute("SELECT id FROM ask_file WHERE issue_id=?", (iid,)).fetchone()["id"]
    code, _, out = run.api.get(f"/asks/{iid}/files/{fid}", token=_tok(run, "carol"))
    assert (code, out["error"], out["message"]) == (404, "file_missing", "파일이 없다")
    assert run.api.get(f"/asks/{iid}/files/999999", token=_tok(run, "carol"))[2]["error"] == "not_found"


def test_sent_file_follows_who_can_see_the_ask(run):
    iid = make_ask(run, visible="pair", files=1)
    fid = _sent_file(run, iid, expires=int(time.time()) + 3600)
    assert run.api.get(f"/asks/{iid}/files/{fid}", token=_tok(run, "bob"))[2] == "본문".encode()
    hid = run.api.get(f"/asks/{iid}/files/{fid}", token=_tok(run, "carol"))
    gone = run.api.get("/asks/999999/files/1", token=_tok(run, "carol"))
    assert (hid[0], hid[2]["error"], hid[2]["message"]) == (gone[0], gone[2]["error"], gone[2]["message"])
    other = make_ask(run, visible="all", files=1)
    assert run.api.get(f"/asks/{iid}/files/{run.conn.execute('SELECT id FROM ask_file WHERE issue_id=?', (other,)).fetchone()[0]}",
                       token=_tok(run, "bob"))[0] == 404                       # 다른 요청의 파일 번호


def test_only_the_sender_turns_a_file_off(run):
    iid = make_ask(run, visible="all", files=1)
    fid = _sent_file(run, iid, expires=int(time.time()) + 3600)
    head = journal.head(run.conn)
    assert run.api.post(f"/asks/{iid}/files/{fid}/off", {}, token=_tok(run, "bob"))[0:3:2][0] == 403
    assert run.api.post(f"/asks/{iid}/files/{fid}/off", {}, token=_tok(run, "carol"))[0] == 403
    assert journal.head(run.conn) == head
    pair = make_ask(run, visible="pair", files=1)
    assert run.api.post(f"/asks/{pair}/files/1/off", {}, token=_tok(run, "carol"))[2]["message"] == "없는 요청이다"
    code, _, out = run.api.post(f"/asks/{iid}/files/{fid}/off", {}, token=_tok(run, "alice"))
    assert code == 200 and out["seq"] is not None and journal.head(run.conn) == out["seq"] > head
    assert run.api.get(f"/asks/{iid}/files/{fid}", token=_tok(run, "bob"))[2]["error"] == "file_expired"
    last = run.conn.execute("SELECT entity, op, data FROM team_change ORDER BY seq DESC LIMIT 1").fetchone()
    assert (last["entity"], last["op"]) == ("ask", "update") and json.loads(last["data"])["files"][0]["expires"] > 0
    assert disk() == [str(fid)]                                                 # 본문은 다음 쓰기 때 지운다
    save(run)
    assert disk() == []


def test_draft_file_survives_a_sweep_until_30_days(run):
    did = save(run)[2]["draft"]["id"]
    upload(run, did)
    now = int(time.time())
    askfile.sweep(run.conn, now)
    assert len(disk()) == 1 and rows(run, "ask_file") == 1                       # expires=0 은 기한으로 안 친다

    def age(days):
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now - days * 86400))
        with db.tx(run.conn):
            run.conn.execute("UPDATE ask_draft SET updated=? WHERE id=?", (stamp, did))

    age(29)
    askfile.sweep(run.conn, now)
    assert len(disk()) == 1 and rows(run, "ask_draft") == 1
    age(31)
    askfile.sweep(run.conn, now)
    assert disk() == [] and rows(run, "ask_file") == 0 and rows(run, "ask_draft") == 0


def test_deleting_a_person_removes_their_draft_file_bodies(run):
    uid = people_srv.add(run.conn, "dave", name="Dave")["id"]          # 토큰이 없어야 지울 수 있다
    with db.tx(run.conn):
        did = run.conn.execute("INSERT INTO ask_draft(owner_id, kind, body, by, rev, updated) VALUES (?, 'request', '{}', 'agent', 1, ?)",
                               (uid, time.strftime("%Y-%m-%dT%H:%M:%S"))).lastrowid
        fid = run.conn.execute("INSERT INTO ask_file(owner_id, draft_id, name, sha256, bytes) VALUES (?, ?, 'a.txt', 'x', 1)",
                               (uid, did)).lastrowid
    askfile.write_body(fid, b"x")
    other = save(run)[2]["draft"]["id"]
    upload(run, other)
    assert len(disk()) == 2
    people_srv.delete(run.conn, uid, me=run.user_id("alice"))
    assert len(disk()) == 1 and str(fid) not in disk() and rows(run, "ask_file") == 1 and rows(run, "ask_draft") == 1


# ── 보여 주는 꼴 ──────────────────────────────────────────────────────

def test_html_view_has_sandbox_and_svg_downloads():
    resp = askfile.view_response({"name": "보고서.html"}, "<html>ok</html>".encode())
    h = dict(resp.headers)
    assert resp.ctype == "text/html; charset=utf-8" and "sandbox" in h["Content-Security-Policy"]
    assert h["Content-Security-Policy"].startswith(api_report_csp()) and h["X-Content-Type-Options"] == "nosniff"
    assert h["Cache-Control"] == "no-store" and h["Content-Disposition"].startswith("inline;")
    svg = askfile.view_response({"name": "그림.svg"}, b"<svg onload='x()'/>")
    assert svg.ctype == "application/octet-stream" and dict(svg.headers)["Content-Disposition"].startswith("attachment;")
    pdf = askfile.view_response({"name": "a.pdf"}, b"%PDF-1.7 ...")
    assert pdf.ctype == "application/pdf" and "Content-Security-Policy" not in dict(pdf.headers)


def _raw_headers(run, path, token):
    """한 번 불러 머리 줄을 (이름, 값) 목록으로 받는다 — 사전으로 접으면 두 번 나간 머리가 가려진다."""
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", run.srv.server_address[1], timeout=30)
    try:
        c.request("GET", "/api/v1" + path, headers={"Authorization": f"Bearer {token}"})
        r = c.getresponse()
        r.read()
        return r.status, r.getheaders()
    finally:
        c.close()


def test_nosniff_goes_out_exactly_once_on_file_and_json_responses(run):
    did = save(run)[2]["draft"]["id"]
    fid = upload(run, did, name="a.html", data=b"<p>x</p>")[2]["file"]["id"]
    code, headers = _raw_headers(run, f"/asks/drafts/{did}/files/{fid}", _tok(run, "alice"))
    assert code == 200 and [k for k, _ in headers].count("X-Content-Type-Options") == 1
    assert [k for k, _ in headers].count("Cache-Control") == 1       # 같은 길의 다른 머리도 두 번 안 나간다
    code, headers = _raw_headers(run, "/asks/drafts", _tok(run, "alice"))                     # 파일이 아닌 응답에도 하나는 있다
    assert code == 200 and [k for k, _ in headers].count("X-Content-Type-Options") == 1


def api_report_csp():
    import issue_report
    return issue_report.REPORT_CSP


@pytest.mark.parametrize("name,data,inline", [
    ("보고서.html", PNG, "image/png"),
    ("a.txt", b"\xff\xfe\x00", None),
    ("a.sql", "SELECT 1".encode(), "text/plain; charset=utf-8"),
    ("a.png", b"<html>", None),
    ("a.txt", b"ab\x00cd", None),
    ("a.html", b"\xff\xfe", None),
    ("a.exe", b"abc", None),
    ("noext", b"abc", None),
    ("a.PDF", b"%PDF-1.4", "application/pdf"),
    ("x.bin", b"\xff\xd8\xff\xe0abc", "image/jpeg"),
    ("x.bin", b"GIF89a....", "image/gif"),
    ("x.bin", b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image/webp"),
    ("x.bin", b"RIFF\x00\x00\x00\x00WAVEfmt ", None),
    ("a.md", "# 제목".encode(), "text/plain; charset=utf-8"),
    ("a.htm", "<p>한글</p>".encode(), "text/html; charset=utf-8"),
])
def test_view_type_comes_from_the_fixed_table(name, data, inline):
    assert askfile.view_type(name, data) == inline
    resp = askfile.view_response({"name": name}, data)
    assert resp.ctype == (inline or "application/octet-stream")
    assert dict(resp.headers)["X-Content-Type-Options"] == "nosniff"


def test_content_disposition_is_escaped():
    for name in ("보고서 \"최종\".txt", "a\r\nSet-Cookie: x=1.txt", "a\\b;c.txt"):
        resp = askfile.view_response({"name": name}, b"abc")
        disp = dict(resp.headers)["Content-Disposition"]
        assert "\r" not in disp and "\n" not in disp and '"최종"' not in disp
        assert "filename*=UTF-8''" in disp and disp.isascii()
    kor = dict(askfile.view_response({"name": "보고서.txt"}, b"x").headers)["Content-Disposition"]
    assert "filename*=UTF-8''%EB%B3%B4%EA%B3%A0%EC%84%9C.txt" in kor


def test_names_are_cleaned_when_stored(run):
    did = save(run)[2]["draft"]["id"]
    got = upload(run, did, name="../../a\r\nb.txt")[2]["file"]["name"]
    assert got == ".._.._ab.txt"
    assert upload(run, did, name="  ")[2]["error"] == "bad_request"


def test_set_days_only_for_my_draft_and_known_days(run):
    did = save(run, title="t")[2]["draft"]["id"]
    fid = upload(run, did)[2]["file"]["id"]
    alice, bob = run.user_id("alice"), run.user_id("bob")

    def days():
        return run.conn.execute("SELECT days FROM ask_file WHERE id=?", (fid,)).fetchone()[0]
    with db.tx(run.conn):
        askfile.set_days(run.conn, alice, did, fid, 30)
    assert days() == 30
    with db.tx(run.conn):
        askfile.set_days(run.conn, bob, did, fid, 1)
        askfile.set_days(run.conn, alice, did + 1, fid, 1)
        for bad in (2, 0, True, None):
            with pytest.raises(ApiError):
                askfile.set_days(run.conn, alice, did, fid, bad)
    assert days() == 30


def _drop(run, did, **extra):
    return run.api.call("POST", f"/asks/drafts/{did}/drop", {"op_id": op(), **extra}, token=_tok(run, "bob"))


def test_agent_drop_of_a_person_saved_answer_draft_needs_the_current_rev(run, ask):
    """사람이 마지막에 저장한 답 초안은 읽은 rev 로만 버린다 — 저장과 같은 409 rev_changed."""
    _, _, first = answer(run, ask, [{"seq": 1, "answer": "Claude 답"}])
    saved = _person(run, ask, [{"seq": 1, "answer": "Claude 답"}, {"seq": 2, "answer": "사람이 쓴 답"}], rev=first["draft"]["rev"])
    did = saved["id"]
    for extra in ({}, {"rev": first["draft"]["rev"]}):                       # rev 가 없거나 옛것
        code, _, out = _drop(run, did, **extra)
        assert (code, out["error"]) == (409, "rev_changed") and out["draft"]["rev"] == saved["rev"]
        assert rows(run, "ask_draft") == 1                                    # 사람이 쓴 답은 그대로
    assert _drop(run, did, rev=saved["rev"])[0] == 200 and rows(run, "ask_draft") == 0


def test_agent_drop_still_needs_the_rev_after_it_rewrote_its_own_line(run, ask):
    """에이전트가 제 줄을 다시 올려 마지막에 쓴 쪽이 되어도, 사람이 쓴 줄이 남아 있으면 rev 없이는 못 버린다."""
    _, _, first = answer(run, ask, [{"seq": 1, "answer": "Claude 답"}])
    saved = _person(run, ask, [{"seq": 1, "answer": "Claude 답"}, {"seq": 2, "answer": "사람이 쓴 답"}], rev=first["draft"]["rev"])
    _, _, again = answer(run, ask, [{"seq": 1, "answer": "Claude 새 답"}], rev=saved["rev"])
    assert again["draft"]["by"] == "agent"
    code, _, out = _drop(run, saved["id"])
    assert (code, out["error"]) == (409, "rev_changed") and rows(run, "ask_draft") == 1
    assert _drop(run, saved["id"], rev=again["draft"]["rev"])[0] == 200 and rows(run, "ask_draft") == 0


def test_agent_drop_without_rev_still_works_for_its_own_answer_draft_and_request_drafts(run, ask):
    _, _, first = answer(run, ask, [{"seq": 1, "answer": "Claude 답"}])
    assert first["draft"]["by"] == "agent" and _drop(run, first["draft"]["id"])[0] == 200
    did = save(run, "bob")[2]["draft"]["id"]
    assert _drop(run, did)[0] == 200 and rows(run, "ask_draft") == 0
