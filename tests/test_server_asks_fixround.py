"""팀원 요청 서버 고침 판(이슈 #20494) — 비밀값 검사를 덩어리로 훑기, 「비밀값이 아니다」가 값을 묶기, 글 아닌 꼴의 글 파일,
거절·거둠·끝냄이 답 초안을 지우기, 요청 토큰 접두, 초안이 `op_seen` 에 안 남기, 옛 콘솔용 물음 안내글, 파일 폴더 경로.

비밀값 시험의 값은 조각을 이어 짓는다 — 커밋 마스킹과 발행 게이트가 이 파일을 안 건드리게."""
import json
import re

import pytest

import pubgate

from server import askfile, asksecret, conntoken
from server_ask_fixture import run      # noqa: F401
from server_api_fixture import op
from test_server_asks_turn import ANSWERS, SECRET, call, draft, send, sent, turn, upload

SECRET2 = "ghp" + "_" + "Zy9" * 10
RULES = [rx for rx, _ in pubgate.scrub_module().PATTERNS]

# 한 줄 또는 여러 줄에 걸친 걸림들 — 덩어리 경계가 어디에 와도 같은 것이 걸려야 한다
TEXTS = [
    "",
    SECRET,
    f"앞 {SECRET} 뒤\n둘째 줄\n{SECRET2}",
    "\n".join(f"line {n} ghp_{'Ab3' * 10} 끝" for n in range(30)),
    f"PASS" "WORD = \"" + "hunter2" * 2 + f"\"\nssh" "pass -p '" + "abcdef12" + "' ssh x\nmy" "sql -u root -" "p" + "Secret99" + f" db\n{SECRET}",
    "Authorization:\n      Bearer " + "abcdefghijklmnop0123456789" + "\nzz\nhttps://user:" + "pw12345" + "@host/x\n",
    "x" * 300 + f" {SECRET} " + "y" * 300 + f" {SECRET2}",                       # 한 줄이 덩어리보다 훨씬 길다
    f"{SECRET}{SECRET}{SECRET2}\n\n\n" + "a b c\n" * 200 + f"AKIA{'A1' * 8}",      # 붙은 걸림들
    "sk-ant-" + "q" * 60 + "\n" + "m" * 50 + "\n" + f"sk-{'z' * 45}",
]


@pytest.fixture(autouse=True)
def _no_pause(monkeypatch):
    monkeypatch.setattr(asksecret, "_pause", lambda: None)      # 덩어리 사이 쉼은 시험을 늘릴 뿐이다 — 쉼을 세는 시험은 스스로 바꾼다


def whole(rx, text):
    return [(m.start(), m.group(0)) for m in rx.finditer(text)]


# ── 1. 덩어리로 훑기 ──────────────────────────────────────────────────

@pytest.mark.parametrize("chunk", [7, 64, 100, 257])
def test_chunked_find_equals_whole_text(chunk):
    for rx in RULES:
        for text in TEXTS:
            assert list(asksecret._find(rx, text, chunk=chunk, overlap=500, slack=7)) == whole(rx, text), (rx.pattern[:40], chunk)


def test_secret_across_a_chunk_boundary_is_found_once():
    text = "가" * 50 + SECRET + "나" * 50
    for chunk in range(40, 120):                                    # 경계가 걸림 한가운데 오는 경우를 다 지난다
        rx = next(r for r in RULES if r.search(SECRET))
        assert list(asksecret._find(rx, text, chunk=chunk, overlap=600, slack=0)) == [(50, SECRET)]


@pytest.mark.parametrize("chunk", [11, 64, 200])
def test_hits_and_lines_are_the_same_as_unchunked(monkeypatch, chunk):
    parts = [("본문", t) for t in TEXTS] + [("파일 a.txt", "\n".join(TEXTS))]
    want = asksecret.hits(parts)
    monkeypatch.setattr(asksecret, "CHUNK", chunk)
    monkeypatch.setattr(asksecret, "OVERLAP", 500)
    monkeypatch.setattr(asksecret, "SLACK", 5)
    got = asksecret.hits(parts)
    assert list(got) == list(want) and got.key == want.key and len(want) > 20
    assert [h["line"] for h in got if h["where"] == "본문"][:2] == [1, 1]            # 줄 번호는 덩어리가 아니라 글 전체 기준


def test_it_pauses_between_windows_and_bounds_a_long_line(monkeypatch):
    pauses = []
    monkeypatch.setattr(asksecret, "_pause", lambda: pauses.append(1))
    monkeypatch.setattr(asksecret, "CHUNK", 1000)
    monkeypatch.setattr(asksecret, "SLACK", 100)
    text = "q" * 20_000 + SECRET                                  # 줄바꿈 없는 한 줄
    found = asksecret.hits([("파일 a.txt", text)])
    assert [(h["line"], h["rule"]) for h in found] == [(1, "secret:github-token")]
    rules = len(asksecret._rules())
    assert len(pauses) >= rules * 20                                # 규칙마다 20개가 넘는 덩어리로 끊겼다


def test_default_sizes_are_what_the_report_says():
    assert asksecret.CHUNK == 256 * 1024 and asksecret.OVERLAP >= 8 * 1024


# ── 2. 「비밀값이 아니다」는 값을 묶는다 ──────────────────────────────

def test_allow_binds_the_values_not_only_the_places(run, capsys):
    d = draft(run, body=f"토큰 {SECRET}")
    code, first = send(run, d)
    assert (code, first["error"]) == (422, "secret_found") and re.fullmatch(r"[0-9a-f]{64}", first["allow"])
    code, out = call(run, "/asks/drafts", {"op_id": op(), "draft_id": d["id"], "rev": d["rev"], "body": f"토큰 {SECRET2}"})
    d2 = out["draft"]
    code, second = send(run, d2, allow=first["allow"])                      # 같은 자리, 같은 규칙, 다른 값
    assert (code, second["error"]) == (422, "secret_found") and second["allow"] != first["allow"]
    assert second["hits"] == first["hits"]
    seen = json.dumps([tuple(r) for r in run.conn.execute("SELECT * FROM op_seen")], ensure_ascii=False)   # 막힌 보내기들이 남긴 것
    everything = json.dumps([first, second]) + seen + "".join(capsys.readouterr())
    assert SECRET not in everything and SECRET2 not in everything
    assert send(run, d2, allow=second["allow"])[0] == 201                  # 같은 값이면 통과한다(나간 글은 요청에 있다)


def test_allow_key_does_not_hold_a_bare_value_hash(run):
    import hashlib
    found = asksecret.hits([("본문", f"토큰 {SECRET}")])
    row = json.dumps([["본문", 1, "secret:github-token"]], ensure_ascii=False)
    assert found.key != hashlib.sha256(row.encode()).hexdigest()
    assert found.key != hashlib.sha256(SECRET.encode()).hexdigest()
    assert all(set(h) == {"where", "line", "rule"} for h in found)


# ── 3. UTF-8 이 아닌 글 파일 ──────────────────────────────────────────

def test_scan_text_of_non_utf8_text_files():
    s = "비밀 " + SECRET + " 끝"
    cp949 = ("테이블 목록 " + SECRET).encode("cp949")
    assert SECRET in askfile.scan_text_of("옛글.txt", cp949)                              # CP949 안의 ASCII 비밀값
    assert SECRET in askfile.scan_text_of("a.log", s.encode("utf-16"))                    # BOM 있는 UTF-16(LE)
    assert SECRET in askfile.scan_text_of("a.csv", b"\xfe\xff" + s.encode("utf-16-be"))    # UTF-16 BE
    assert SECRET in askfile.scan_text_of("a.html", s.encode("utf-16"))
    assert SECRET in askfile.scan_text_of("a.txt", s.encode("utf-8"))
    assert askfile.scan_text_of("그림.png", b"\x89PNG\r\n\x1a\n\0" + SECRET.encode()) is None   # 진짜 바이너리는 건너뛴다
    assert askfile.scan_text_of("a.txt", b"abc\0def") is None                                # BOM 없는 NUL 은 바이너리
    assert SECRET in askfile.scan_text_of("설정.reg", s.encode("utf-16"))                  # BOM 이 있으면 확장자를 안 가린다
    assert askfile.scan_text_of("a.bin", cp949) is None                                      # 글 확장자가 아니면 UTF-8 만
    assert askfile.text_of(cp949) is None and askfile.text_of(s.encode()) == s              # 보여 주기 쪽 잣대는 그대로


def test_non_utf8_text_files_are_scanned_on_send(run):
    d = draft(run)
    upload(run, d["id"], "옛글.txt", ("테이블 목록 " + SECRET).encode("cp949"))
    code, out = send(run, run.api.call("GET", f"/asks/drafts/{d['id']}", token=run.ask_tokens["alice"])[2]["draft"])
    assert (code, out["error"], [h["where"] for h in out["hits"]]) == (422, "secret_found", ["파일 옛글.txt"])
    d = draft(run, title="둘째")
    d = upload(run, d["id"], "u16.log", f"두 줄\n{SECRET2}".encode("utf-16"))
    code, out = send(run, d)
    assert [(h["where"], h["line"]) for h in out["hits"]] == [("파일 u16.log", 2)] and SECRET2 not in json.dumps(out)
    d = draft(run, title="그림")
    d = upload(run, d["id"], "그림.png", b"\x89PNG\r\n\x1a\n\0" + SECRET.encode())
    assert send(run, d)[0] == 201


# ── 4. 거절·거둠·끝냄은 답 초안을 지운다 ──────────────────────────────

def _answer_draft(run, iid, who="bob"):
    code, _, out = run.api.call("POST", f"/asks/{iid}/draft", {"op_id": op(), "answers": [{"seq": 1, "answer": "쓰는 중"}]},
                                token=run.ask_tokens[who])
    assert code == 201, out


def _drafts(run, iid):
    return run.conn.execute("SELECT COUNT(*) FROM ask_draft WHERE kind='answer' AND issue_id=?", (iid,)).fetchone()[0]


@pytest.mark.parametrize("action,who", [("decline", "bob"), ("withdraw", "alice")])
def test_decline_and_withdraw_delete_the_answer_draft(run, action, who):
    iid = sent(run)["issue_id"]
    _answer_draft(run, iid)
    assert _drafts(run, iid) == 1
    extra = {"text": "못 한다"} if action == "decline" else {"text": "접는다"}
    code, out = turn(run, iid, action, who, **extra)
    assert code == 200, out
    assert _drafts(run, iid) == 0


def test_close_deletes_a_left_over_answer_draft(run):
    iid = sent(run)["issue_id"]
    _answer_draft(run, iid)
    run.conn.execute("UPDATE ask SET state='answered' WHERE issue_id=?", (iid,))       # 답이 이미 나간 뒤에 남은 것(옛 쓰기가 남겼을 때)
    run.conn.commit()
    assert call(run, f"/asks/{iid}/close", {"op_id": op()}, "alice")[0] == 200
    assert _drafts(run, iid) == 0


def test_a_failed_decline_keeps_the_draft(run):
    iid = sent(run)["issue_id"]
    _answer_draft(run, iid)
    assert turn(run, iid, "decline", "bob")[0] == 422                                  # 까닭 글이 없다
    assert _drafts(run, iid) == 1


# ── 5. 요청 토큰 접두 ─────────────────────────────────────────────────

def test_request_token_has_its_own_prefix(run):
    uid = run.user_id("alice")
    _tid, req = conntoken.issue(run.conn, uid, "ask", scope=conntoken.ASK)
    _tid, con = conntoken.issue(run.conn, uid, "pc")
    assert req.startswith("wda_") and con.startswith("wdc_")
    assert conntoken.lookup(run.conn, req)["scope"] == conntoken.ASK and conntoken.lookup(run.conn, con)["scope"] == ""
    assert conntoken.lookup(run.conn, "wda_") is None and conntoken.lookup(run.conn, "wda_nope") is None


def test_prefix_and_scope_must_agree(run):
    uid = run.user_id("alice")
    tid, req = conntoken.issue(run.conn, uid, "ask", scope=conntoken.ASK)
    tid2, con = conntoken.issue(run.conn, uid, "pc")
    run.conn.execute("UPDATE conn_token SET scope='' WHERE id=?", (tid,))         # wda_ 인데 연결 토큰 칸
    run.conn.execute("UPDATE conn_token SET scope='ask' WHERE id=?", (tid2,))      # wdc_ 인데 요청 토큰 칸
    run.conn.commit()
    assert conntoken.lookup(run.conn, req) is None and conntoken.lookup(run.conn, con) is None


def test_the_pre_branch_lookup_rule_rejects_a_request_token(run):
    """이전 판 `lookup` 의 첫 거름은 「`wdc_` 로 시작하고 `wdc_` 만은 아니다」였다 — 새 요청 토큰은 거기서 떨어져, 서버를 되돌려도 401 이다."""
    def old_rule(token):
        return isinstance(token, str) and token.startswith("wdc_") and token != "wdc_"

    _tid, req = conntoken.issue(run.conn, run.user_id("alice"), "ask", scope=conntoken.ASK)
    _tid, con = conntoken.issue(run.conn, run.user_id("alice"), "pc")
    assert old_rule(req) is False and old_rule(con) is True
    assert run.api.call("GET", "/me", token=req)[0] == 403                      # 새 서버: 사람 끝점은 ask_only


def test_every_wdc_check_still_means_a_connection_token():
    """콘솔이 토큰 파일에서 받는 것은 연결 토큰이다 — 요청 토큰은 거기 못 든다(`wdc_` 검사가 그대로 맞다)."""
    import teamapi
    assert teamapi.TOKEN_PREFIX == "wdc_" and conntoken.PREFIX == "wdc_" and conntoken.ASK_PREFIX == "wda_"
    assert not "wda_abc".startswith(teamapi.TOKEN_PREFIX)


# ── 6. 초안은 op_seen 에 글을 안 남긴다 ───────────────────────────────

def _seen_rows(run):
    return [dict(r) for r in run.conn.execute("SELECT * FROM op_seen")]


def _save(run, oid, body, who="alice", **extra):
    return run.api.call("POST", "/asks/drafts", {"op_id": oid, **body, **extra}, token=run.ask_tokens[who])


TEXT = "지울 글 몸통 12345"


def test_draft_text_is_not_kept_in_op_seen_and_replay_follows_the_current_draft(run):
    oid = op()
    code, _, first = _save(run, oid, {"to": "bob", "title": TEXT, "body": TEXT, "repo": "edge"})
    assert code == 201 and first["draft"]["body"]["title"] == TEXT
    assert TEXT not in json.dumps(_seen_rows(run), ensure_ascii=False)
    stored = json.loads(_seen_rows(run)[0]["response"])
    assert stored["draft"] == {"id": first["draft"]["id"], "rev": 1}
    # 같은 op_id 같은 본문 — 초안이 있으면 지금 초안으로
    code, _, again = _save(run, oid, {"to": "bob", "title": TEXT, "body": TEXT, "repo": "edge"})
    assert code == 201 and again["replayed"] is True and again["draft"] == first["draft"]
    # 그 사이 고쳤으면 지금 글
    run.api.call("POST", "/asks/drafts", {"op_id": op(), "draft_id": first["draft"]["id"], "rev": 1, "title": "바뀐 제목"},
                 token=run.ask_tokens["alice"])
    code, _, again = _save(run, oid, {"to": "bob", "title": TEXT, "body": TEXT, "repo": "edge"})
    assert again["draft"]["body"]["title"] == "바뀐 제목" and again["draft"]["rev"] == 2 and again["replayed"] is True
    # 다른 본문이면 충돌
    code, _, bad = _save(run, oid, {"to": "bob", "title": "다른", "repo": "edge"})
    assert (code, bad["error"]) == (409, "op_conflict")
    # 지운 뒤에는 꼭 필요한 것(번호·rev)만
    drop = op()
    code, _, out = run.api.call("POST", f"/asks/drafts/{first['draft']['id']}/drop", {"op_id": drop}, token=run.ask_tokens["alice"])
    assert code == 200 and out["draft"]["body"]["title"] == "바뀐 제목"
    assert "바뀐 제목" not in json.dumps(_seen_rows(run), ensure_ascii=False)
    code, _, again = _save(run, oid, {"to": "bob", "title": TEXT, "body": TEXT, "repo": "edge"})
    assert again["draft"] == {"id": first["draft"]["id"], "rev": 1} and again["replayed"] is True
    code, _, again = run.api.call("POST", f"/asks/drafts/{first['draft']['id']}/drop", {"op_id": drop}, token=run.ask_tokens["alice"])
    assert again["draft"]["id"] == first["draft"]["id"] and again["replayed"] is True and "body" not in again["draft"]


def test_a_replay_never_hands_out_someone_elses_draft(run):
    oid = op()
    code, _, first = _save(run, oid, {"to": "bob", "title": TEXT, "repo": "edge"})
    row = run.conn.execute("SELECT * FROM op_seen").fetchone()
    # 같은 번호의 초안이 이제 남의 것이어도(행을 억지로 바꿔) 쓴 사람의 응답에는 남의 글이 안 실린다
    run.conn.execute("UPDATE ask_draft SET owner_id=? WHERE id=?", (run.user_id("bob"), first["draft"]["id"]))
    run.conn.commit()
    code, _, again = _save(run, oid, {"to": "bob", "title": TEXT, "repo": "edge"})
    assert again["draft"] == {"id": first["draft"]["id"], "rev": 1} and row["user_id"] == run.user_id("alice")


def test_other_draft_endpoints_store_no_draft_text(run):
    d = draft(run, body=TEXT)
    q = f"op_id={op()}&name=a.txt&days=1"
    run.api.call("POST", f"/asks/drafts/{d['id']}/files?{q}", raw=b"x", ctype="application/octet-stream", token=run.ask_tokens["alice"])
    dump = json.dumps(_seen_rows(run), ensure_ascii=False)
    assert TEXT not in dump and "표가 있나" not in dump
    iid = sent(run)["issue_id"]
    _answer_draft(run, iid)
    assert "쓰는 중" not in json.dumps(_seen_rows(run), ensure_ascii=False)


def test_send_and_turn_rows_hold_only_what_the_sent_ask_shows(run):
    d = draft(run, body="나가는 본문")
    code, out = send(run, d)
    assert code == 201
    iid = out["ask"]["issue_id"]
    _answer_draft(run, iid)
    code, _ = turn(run, iid, "answer", "bob", rev=1, answers=ANSWERS)
    assert code == 200
    rows = [r for r in _seen_rows(run) if r["route"].endswith(("/send", "/turn"))]
    assert len(rows) == 2
    for r in rows:
        body = json.loads(r["response"])
        assert "draft" not in body and "answer_draft" not in body, r["route"]
        if "ask" in body:
            assert set(body) <= {"ask", "epoch", "seq"}
    assert "쓰는 중" not in json.dumps(_seen_rows(run), ensure_ascii=False)


# ── 7. 옛 콘솔이 보는 물음 안내 ───────────────────────────────────────

def _bodies(run, iid):
    return [r["body"] for r in run.conn.execute("SELECT body FROM issue_decision WHERE issue_id=? ORDER BY seq", (iid,))]


def test_question_body_tells_an_old_console_where_to_answer(run, monkeypatch):
    monkeypatch.setenv("WATCHDOG_OPS", "https://srv.example/watchdog/")
    ask = sent(run)
    want = f"답은 팀 서버 화면에서 한다 — https://srv.example/watchdog/ask/{ask['issue_id']}"
    assert _bodies(run, ask["issue_id"]) == [want] * 3
    assert all(q["body"] == "" for q in ask["questions"])                        # 읽는 쪽(포털·명령)은 이 글을 물음의 내용으로 안 받는다
    got = run.api.call("GET", f"/asks/{ask['issue_id']}", token=run.ask_tokens["alice"])[2]["ask"]
    assert all(q["body"] == "" for q in got["questions"])


def test_question_body_without_a_configured_address_has_no_link(run, monkeypatch):
    monkeypatch.delenv("WATCHDOG_OPS", raising=False)
    ask = sent(run)
    assert _bodies(run, ask["issue_id"]) == ["답은 팀 서버 화면에서 한다"] * 3
    assert all(q["body"] == "" for q in ask["questions"])


# ── 8. 파일 폴더 ──────────────────────────────────────────────────────

def test_files_dir_ignores_a_trailing_slash(monkeypatch):
    import issue_file
    monkeypatch.setattr(issue_file, "FILES_DIR", "/srv/watchdog/files/")
    assert askfile.files_dir() == "/srv/watchdog/ask-files"
    monkeypatch.setattr(issue_file, "FILES_DIR", "/srv/watchdog/files")
    assert askfile.files_dir() == "/srv/watchdog/ask-files"


# ── 9. 답 기한이 지났나(서버 시계) ────────────────────────────────────

def _set_due(run, iid, due, state="waiting"):
    run.conn.execute("UPDATE ask SET due_at=?, state=? WHERE issue_id=?", (due, state, iid))
    run.conn.commit()


def _view_and_row(run, iid):
    ask = run.api.call("GET", f"/asks/{iid}", token=run.ask_tokens["bob"])[2]["ask"]
    row = [a for a in run.api.call("GET", "/asks?box=in", token=run.ask_tokens["bob"])[2]["asks"] if a["issue_id"] == iid][0]
    return ask, row


def test_overdue_is_computed_when_answering_and_not_in_the_journal(run):
    from server import journal
    iid = sent(run)["issue_id"]
    ask, row = _view_and_row(run, iid)
    assert ask["overdue"] is False and row["overdue"] is False                       # 기한 없음
    _set_due(run, iid, "2000-01-01T00:00:00")
    ask, row = _view_and_row(run, iid)
    assert ask["overdue"] is True and row["overdue"] is True                         # 지났고 기다리는 중
    _set_due(run, iid, "2999-01-01T00:00:00")
    ask, row = _view_and_row(run, iid)
    assert ask["overdue"] is False and row["overdue"] is False                       # 아직 안 지남
    _set_due(run, iid, "2000-01-01T00:00:00", state="answered")
    ask, row = _view_and_row(run, iid)
    assert ask["overdue"] is False and row["overdue"] is False                       # 기다리는 중이 아님
    assert "overdue" not in journal.ask_row(run.conn, iid)
    assert not any("overdue" in r["data"] for r in run.conn.execute("SELECT data FROM team_change WHERE entity='ask'"))
