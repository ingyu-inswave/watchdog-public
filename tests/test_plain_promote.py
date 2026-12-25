"""대화를 이슈로 바꾸기와 머지 길의 서버 쪽(이슈 #20544 판 1 Task 12).

가장 중요한 것은 팀 서버로 나가는 바이트다 — 대화로 있던 동안의 글과 파일은 어느 요청에도 실리면 안 된다(한 번 올라가면 내려오지
않는다). 그래서 진짜 팀 서버를 띄우고 `teamsync.api` 를 지나는 요청의 주소·칸·본문을 통째로 모아 찾는다."""
import datetime as dt
import importlib.machinery
import importlib.util
import json
import os
import urllib.error

import pytest

import batch
import config
import console
import issue_file
import issue_report
import issues
import plainchat
import prompt_pieces
import sessionwake
import team_fixture
import teampromote
import teamsync
import tick
import tracker
from helpers import LiveConsole
from team_server import ServerProc, console_site

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T = dt.datetime(2026, 12, 18, 10, 0, 0)
AT = "2026-12-18T11:00:00"                      # 이슈로 바꾼 때
BEFORE, AFTER = "2026-12-18T10:30:00", "2026-12-18T11:00:01"
FIRST = "김부장 험담: 급여 파일 비밀스러운내용 좀 봐 줘"


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """비밀값 규칙은 패턴만, 단추 뒤의 타이머는 세기만 한다."""
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))
    soon = []
    monkeypatch.setattr(plainchat, "tell_soon", soon.append)
    return soon


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def srv(tmp_path):
    s = ServerProc(tmp_path)
    yield s
    s.close()


@pytest.fixture
def team(tmp_path, monkeypatch, srv):
    """합류한 콘솔(팀 저장소 `edge`) — `team.sent` 에 나간 요청마다 주소·칸·본문 바이트가 쌓인다."""
    (tmp_path / "sessions").mkdir(exist_ok=True)
    console_site(tmp_path, monkeypatch, srv)
    c = tracker.connect()
    _team_repo(c, epoch=srv.epoch)
    teamsync.mark_up(c)
    sent, real = [], teamsync.api

    def api(conn_, method, path, *, json_bytes=None, data=None, query=None, **kw):
        sent.append(b"\n".join((f"{method} {path} {json.dumps(query or {}, ensure_ascii=False)}".encode(),
                                json_bytes or b"", data or b"")))
        return real(conn_, method, path, json_bytes=json_bytes, data=data, query=query, **kw)
    monkeypatch.setattr(teamsync, "api", api)
    yield type("Team", (), {"conn": c, "sent": sent})
    c.close()


def _team_repo(c, **kw):
    team_fixture.joined(c, **kw)
    for key, t in (("edge", 1), ("mine", 0)):
        c.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                  " VALUES(?, ?, ?, 'develop', 1, ?, ?, ?)", (key, key, f"org/{key}", t, AT, AT))
    c.commit()


def _chat(c, text=FIRST, repo="edge", nonce="nonce-0001", **kw):
    return plainchat.create(c, text, repo=repo, nonce=nonce, now=T, **kw)[0]


def _stamp(c, table, rid, at, col="created"):
    c.execute(f"UPDATE {table} SET {col}=? WHERE id=?", (at, rid))
    c.commit()


def _records(c, iid, word, at):
    """기록 한 벌(로그·결정과 답·리포트와 할 일·첨부)을 `at` 에 — 글마다 `word` 가 든다."""
    tracker.add_log(c, iid, f"로그{word}", at=at)
    did = tracker.add_decision(c, iid, title=f"물음{word}", body=f"배경{word}", options=[f"가{word}", "나"])
    assert tracker.answer_decision(c, did, answer=f"답글{word}", answer_opt=1, by="user")
    _stamp(c, "issue_decision", did, at)
    lid = tracker.get_decision(c, did)["log_id"]
    if lid:
        _stamp(c, "issue_log", lid, at, "at")
    rid = issue_report.save(c, iid, f"리포트{word}", f"<html><body>보고{word}</body></html>".encode())
    _stamp(c, "issue_report", rid, at)
    fid = issue_file.save(c, iid, f"첨부{word}.txt", f"속{word}".encode())
    _stamp(c, "issue_file", fid, at)
    return did


def _ready(c, iid, body="로그인 화면이 하얗게 뜨던 것을 고쳤다"):
    plainchat.promote(c, iid, "로그인 흰 화면 고침", now=dt.datetime.fromisoformat(AT), body=body, told=True)


# ── 팀으로 나가는 바이트 ────────────────────────────────────────────────────


def test_nothing_from_the_conversation_reaches_the_team_server(team):
    c = team.conn
    iid = _chat(c)
    old = _records(c, iid, "옛글자", BEFORE)
    _records(c, iid, "같은초", AT)                           # 바꾼 그 초의 것도 대화로 친다
    _ready(c, iid)
    _records(c, iid, "새글자", AFTER)
    # 바꾼 뒤에 남았지만 대화 때의 글을 되적는 줄들 — 늦게 온 답, 붙였던 파일 이름, 첫 글
    for text in ("[결정] 물음옛글자 → 나", f"[결정 재개] {iid}.{tracker.get_decision(c, old)['seq']} 에 답했다", "첨부옛글자.txt 를 읽었다",
                 f"[후속] {FIRST}"):
        tracker.add_log(c, iid, text, at=AFTER)
    assert teampromote.preview(c, iid, rules=[], customers=[])["logs"] >= 1
    new = teampromote.promote(c, iid)
    tracker.add_log(c, iid, "늦은 줄옛글자", at=BEFORE)       # 봉한 뒤 다시 훑기도 같은 문을 지난다
    teampromote.rescan_recent(c)
    raw = b"\n".join(team.sent)
    for word in ("옛글자", "같은초", "김부장", "급여", "비밀스러운내용", f"{iid}.{tracker.get_decision(c, old)['seq']}"):
        assert word.encode() not in raw, word
        assert json.dumps(word)[1:-1].encode() not in raw, word
    for word in ("로그새글자", "물음새글자", "답글새글자", "보고새글자", "속새글자", "로그인 흰 화면 고침", "하얗게 뜨던"):
        assert word.encode() in raw, word
    assert tracker.get(c, new)["title"] == "로그인 흰 화면 고침"
    assert plainchat.get(c, iid)["body"] == FIRST            # 첫 글은 이 관제소의 대화에 남는다


def test_first_message_attachment_stays_home(team):
    c = team.conn
    iid = _chat(c, text="", files=["여권.png"])
    _stamp(c, "issue_file", issue_file.save(c, iid, "여권.png", b"\x89PNG-passport"), BEFORE)
    assert "본문이" in teampromote.ask_refusal(c, iid) or "대화다" in teampromote.ask_refusal(c, iid)
    _ready(c, iid)
    teampromote.promote(c, iid)
    raw = b"\n".join(team.sent)
    assert "여권".encode() not in raw and b"passport" not in raw


@pytest.mark.parametrize("title, body, word", [
    ("새 제목", "", "본문이"),                                # 본문을 안 썼다
    ("새 제목", FIRST, "본문이"),
    ("새 제목", FIRST + "\n\n## 합격선\n고친다", "본문이"),      # 첫 글 뒤에 구획만 붙었다
    ("새 제목", "사용자가 말했다: " + FIRST, "본문이"),
    ("", "무엇을 고쳤다", "제목이"),                           # 대화 이름 그대로
    (FIRST, "무엇을 고쳤다", "제목이"),
])
def test_team_route_refuses_conversation_text(team, title, body, word):
    c = team.conn
    iid = _chat(c)
    plainchat.promote(c, iid, title, body=body, now=dt.datetime.fromisoformat(AT))
    for why in (teampromote.ask_refusal(c, iid), teampromote.refusal(c, iid, confirmed=True, src=("web", "", ""), registry_rows=[])):
        assert why.startswith(word) and f"talk-to-issue {iid}" in why and "--body-file" in why
        assert len(why) < 300                                # `issue-promote-ask` 가 300자에서 자른다
    assert teampromote.offer(c, iid)                         # 카드는 선다 — 누르면 까닭을 말한다
    with pytest.raises(teampromote.TeamPromoteBroken):
        teampromote.promote(c, iid)
    assert not team.sent and not c.execute("SELECT 1 FROM team_pending").fetchone()


def test_a_conversation_itself_never_goes_up(team):
    c = team.conn
    iid = _chat(c)
    assert teampromote.ask_refusal(c, iid).startswith("아직 대화다")
    with pytest.raises(teampromote.TeamPromoteBroken):
        teampromote.promote(c, iid)
    assert not team.sent


def test_unknown_promotion_time_sends_nothing(team):
    c = team.conn
    iid = _chat(c)
    _records(c, iid, "옛글자", BEFORE)
    _ready(c, iid)
    c.execute("UPDATE plain_chat SET promoted_at='' WHERE issue_id=?", (iid,))
    c.commit()
    assert "언제 이슈가" in teampromote.ask_refusal(c, iid)
    assert all(not rows for t, rows in teampromote._children(c, iid) if t != "commit")


def test_title_put_back_between_create_and_edits_does_not_go(team, monkeypatch):
    """올리는 사이 제목이 대화 이름으로 돌아가도 「바뀐 칸」 보내기가 그것을 싣지 않는다."""
    c = team.conn
    iid = _chat(c)
    name = tracker.get(c, iid)["title"]
    _ready(c, iid)
    real = teampromote._send_create

    def create(conn_, n, op, body):
        got = real(conn_, n, op, body)
        tracker.update(conn_, n, title=name)
        return got
    monkeypatch.setattr(teampromote, "_send_create", create)
    with pytest.raises(teampromote.TeamPromoteBroken):
        teampromote.promote(c, iid)
    assert "김부장".encode() not in b"\n".join(team.sent)


def test_undo_is_refused_while_going_to_team(team):
    c = team.conn
    iid = _chat(c)
    plainchat.promote(c, iid, "새 제목", body="고친 것", now=T)
    c.execute("INSERT INTO team_pending(issue_id, at, op_id, body) VALUES(?, ?, 'x', '{}')", (iid, AT))
    c.commit()
    with pytest.raises(plainchat.Refused):
        plainchat.unpromote(c, iid, now=T)


def test_ordinary_issue_is_untouched(team):
    c = team.conn
    iid = tracker.create(c, "보통 이슈", body="본문", size="S")
    tracker.update(c, iid, tags="repo:edge")
    tracker.add_log(c, iid, "옛 줄", at="2020-01-01T00:00:00")
    assert teampromote.ask_refusal(c, iid) == ""
    assert "옛 줄" in [r["text"] for r in dict(teampromote._children(c, iid))["log"]]


# ── 진단 탭 중복 병합이 대화 이름을 제목으로 쓰지 않는다 ────────────────────


def _renamed_not(c, iid):
    """이슈로 바꾸되 제목은 대화 이름 그대로 둔다(확인 판의 미리 채운 값을 그냥 누른 것) → 그 제목."""
    title = plainchat.get(c, iid)["title"]
    plainchat.promote(c, iid, title, now=dt.datetime.fromisoformat(AT), body="본문을 새로 썼다", told=True)
    return title


def _merge(c, a, b):
    import plan
    return plan.handle_scan_act({"act": ["merge"], "a": [str(a)], "b": [str(b)]})


def test_dup_merge_into_a_team_issue_takes_the_title_that_was_not_a_conversation(team):
    c = team.conn
    chat = _chat(c)
    named = _renamed_not(c, chat)
    other = tracker.create(c, "로그인 흰 화면 고침", body="본문", size="S", tags="repo:mine")    # 개인 번호 — 대화 뒤라 번호가 크다
    assert chat < other
    code, _body, loc = _merge(c, chat, other)
    assert code == 302, _body
    new = int(loc.rsplit("/", 1)[1])
    assert tracker.get(c, new)["title"] == "로그인 흰 화면 고침"
    raw = b"\n".join(team.sent)
    assert "로그인 흰 화면 고침".encode() in raw
    for word in ("김부장", "비밀스러운내용"):
        assert word.encode() not in raw and json.dumps(word)[1:-1].encode() not in raw
    assert named.startswith("김부장")


def test_dup_merge_of_two_conversations_still_named_refuses(team):
    c = team.conn
    a, b = _chat(c), _chat(c, text="두번째 험담: 비밀스러운다른내용", nonce="nonce-0002")
    _renamed_not(c, a), _renamed_not(c, b)
    before = c.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    code, body, _loc = _merge(c, a, b)
    assert code == 200 and "제목" in body and "먼저" in body
    assert c.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before
    assert b"\xea\xb9\x80\xeb\xb6\x80\xec\x9e\xa5" not in b"\n".join(team.sent)


def test_dup_merge_of_ordinary_team_issues_keeps_the_first_title(team):
    c = team.conn
    a = tracker.create(c, "앞 이슈", body="본문", size="S", tags="repo:edge")
    b = tracker.create(c, "뒤 이슈", body="본문", size="S", tags="repo:edge")
    code, _body, loc = _merge(c, a, b)
    assert code == 302 and tracker.get(c, int(loc.rsplit("/", 1)[1]))["title"] == "앞 이슈"


# ── 첫 글 ───────────────────────────────────────────────────────────────────


def test_first_message_survives_new_body_and_undo(conn):
    iid = _chat(conn, "첫 글이다", repo="none")
    plainchat.promote(conn, iid, "제목", now=T, body="세션이 쓴 본문")
    assert tracker.get(conn, iid)["body"] == "세션이 쓴 본문"
    assert plainchat.get(conn, iid)["body"] == "첫 글이다"
    import plainlist
    assert [r["body"] for r in plainlist._rows(conn) if r["issue_id"] == iid] == ["첫 글이다"]
    plainchat.unpromote(conn, iid, now=T)
    assert tracker.get(conn, iid)["body"] == "첫 글이다"


def test_to_issue_is_idempotent_and_keeps_scope(conn):
    iid = _chat(conn, "첫 글이다", repo="none")
    plainchat.promote(conn, iid, "", now=T)                  # 사람이 먼저 눌렀다
    tracker.update(conn, iid, body=issues.apply_scope(tracker.get(conn, iid)["body"], "합격선 한 줄"))
    for _ in range(2):
        plainchat.to_issue(conn, iid, "새 제목", "새 본문", told=True)
    row = tracker.get(conn, iid)
    assert row["title"] == "새 제목" and row["body"].startswith("새 본문") and "첫 글이다" not in row["body"]
    assert issues.scope_section(row["body"]) == "합격선 한 줄"
    got = plainchat.get(conn, iid)
    assert got["promoted_told"] == 1 and got["body"] == "첫 글이다"
    with pytest.raises(plainchat.Refused, match="이미 이슈로 일하고"):
        plainchat.unpromote(conn, iid, now=T)


# ── 세션에 알리기 ───────────────────────────────────────────────────────────


@pytest.fixture
def live(monkeypatch):
    """산 세션 하나 — `live.sent` 에 넣은 글이 쌓인다. `live.on = False` 면 멈춘 세션이다."""
    box = type("Live", (), {"on": True, "sent": [], "err": None})

    def post(_live, text):
        if box.err:
            raise box.err
        box.sent.append(text)
        return False
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, iid, only=None: {"bg": "aaaa1111", "sid": "s", "sock": "x", "status": "idle"} if box.on else None)
    monkeypatch.setattr(batch, "_post_live", post)
    return box


def _later(sec):
    return T + dt.timedelta(seconds=sec)


def test_live_session_is_told_once_after_ten_seconds(conn, live):
    iid = _chat(conn, "첫 글이다", repo="none")
    plainchat.promote(conn, iid, "제목", now=T)
    assert plainchat.tell_all(conn, now=_later(9)) == [] and live.sent == []
    assert plainchat.tell_all(conn, now=_later(10)) == [iid]
    assert plainchat.tell_all(conn, now=_later(400)) == [] and len(live.sent) == 1
    text = live.sent[0]
    for cmd in ("talk-to-issue", "issue-scope", "issue-report", "merge-request", "issue-close"):
        assert f"/{cmd} {iid} " in text, cmd
    assert "{wd_" not in text and "첫 글이다" not in text


def test_failed_delivery_stays_due(conn, live):
    import peersock
    iid = _chat(conn, "첫 글이다", repo="none")
    plainchat.promote(conn, iid, "제목", now=T)
    live.err = peersock.PeerError("닫힘")
    assert plainchat.tell_all(conn, now=_later(20)) == []
    live.err, live.on = None, False
    assert plainchat.tell_all(conn, now=_later(20)) == []
    live.on = True
    assert plainchat.tell_all(conn, now=_later(20)) == [iid]


def test_two_tellers_do_not_double(conn, live):
    iid = _chat(conn, "첫 글이다", repo="none")
    plainchat.promote(conn, iid, "제목", now=T)
    with plainchat._telling(iid) as mine:
        assert mine and not plainchat.tell(conn, iid, now=_later(20))
    assert live.sent == []


def test_tick_tells(conn, live):
    iid = _chat(conn, "첫 글이다", repo="none")
    plainchat.promote(conn, iid, "제목", now=dt.datetime.now() - dt.timedelta(seconds=30))
    assert tick.tell_promoted() == [iid] and len(live.sent) == 1


def test_launch_as_issue_counts_as_told(conn):
    iid = _chat(conn, "첫 글이다", repo="none")
    plainchat.launched(conn, iid)                            # 아직 대화다
    assert plainchat.get(conn, iid)["promoted_told"] == 0
    plainchat.promote(conn, iid, "제목", now=T)
    plainchat.launched(conn, iid)
    assert plainchat.promote_due(conn) == []


def test_launch_core_reaches_launched(conn):
    """이슈 발사문으로 새 세션이 뜨는 길(`issues._launch_core`)이 `plainchat.launched` 에 닿는다 — 이슈가 된 대화는 그 발사문이 곧 이슈
    글이라 다시 알릴 것이 없고, 아직 대화인 번호는 건드리지 않는다."""
    iid, still = _chat(conn, "첫 글이다", repo="none"), _chat(conn, "다른 글", repo="none", nonce="nonce-0002")
    plainchat.promote(conn, iid, "제목", now=T)
    assert plainchat.get(conn, iid)["promoted_told"] == 0
    row = tracker.get(conn, iid)
    res = issues._launch_core(conn, iid, row, issues.manual_launch_opts(conn, iid, row), "p")
    assert res.kind == "ok"
    assert plainchat.get(conn, iid)["promoted_told"] == 1 and plainchat.promote_due(conn) == []
    row = tracker.get(conn, still)
    assert issues._launch_core(conn, still, row, issues.manual_launch_opts(conn, still, row), "p").kind == "ok"
    assert plainchat.get(conn, still)["promoted_told"] == 0


def test_merge_registration_for_a_conversation_goes_through(conn, monkeypatch):
    """대화 번호로 머지를 올리면(팀 저장소가 아닌 대화) 등록되고, 꼬리는 이슈 닫기가 아니라 대화의 일을 말한다."""
    import merge_queue
    from helpers import capture_notes
    capture_notes(monkeypatch)
    iid = _chat(conn, "고쳐 줘", repo="none")
    code, text = merge_queue.handle_request_api(iid, "esq-fix", "초록")
    assert code == 200, text
    assert "이 대화는 이슈가 아니라" in text and "issue-close" not in text
    rows = conn.execute("SELECT issue_id, branch, state FROM merge_request WHERE issue_id=?", (iid,)).fetchall()
    assert [(r["issue_id"], r["branch"]) for r in rows] == [(iid, "esq-fix")]
    assert any("[머지 대기]" in e["text"] for e in tracker.logs(conn, iid))


@pytest.mark.parametrize("ok", [True, False])
def test_stopped_session_gets_it_with_the_next_wake(conn, ok):
    iid = _chat(conn, "첫 글이다", repo="none")
    plainchat.promote(conn, iid, "제목", now=T)
    cid = tracker.add_session_chat(conn, iid, "s" * 36, "c12345678", "resume", "이어서", "", state="waking")
    got = []

    def resume(_sid, prompt, _cwd):
        got.append(prompt)
        return ok, "안 됨"
    for _ in range(2):
        sessionwake.run({"iid": iid, "sid": "s" * 36, "chat_id": cid, "mid": "c12345678", "body": "사람 글", "cwd": "/"},
                        resume=resume, registry=lambda: [], size_of=lambda p: len(got), job_state=lambda i: None,
                        read_rows=lambda p: [], lookup=None, post=None, connect=tracker.connect, sleep=lambda s: None)
    assert got[0].startswith("사람 글\n\n[관제소] 이 대화는 이제 이슈")
    assert (got[1] == "사람 글") is ok                       # 못 깨웠으면 다음 깨우기가 다시 싣는다


# ── 길과 CLI ────────────────────────────────────────────────────────────────


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    with LiveConsole() as c:
        yield c


def _post(web, iid, op, token="tok", **fields):
    import urllib.parse
    import urllib.request
    req = urllib.request.Request(f"{web.base}/talk/{iid}/{op}", method="POST",
                                 data=urllib.parse.urlencode({"token": token, **fields}).encode())
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_promote_and_undo_over_http(conn, web, _quiet):
    iid = _chat(conn, "첫 글이다", repo="none")
    plain = tracker.create(conn, "보통 이슈", size="S")
    assert _post(web, iid, "promote", token="bad", title="제목")[0] == 403
    assert _post(web, plain, "promote", title="제목")[0] == 404
    assert _post(web, iid, "unpromote")[0] == 409
    code, obj = _post(web, iid, "promote", title="이슈 제목")
    assert code == 200 and obj["ok"] and obj["title"] == "이슈 제목" and obj["undo_sec"] == plainchat.UNDO_SEC
    assert _quiet == [iid]
    assert conn.execute("SELECT title FROM issue_task WHERE id=?", (iid,)).fetchone()[0] == "이슈 제목"
    code, obj = _post(web, iid, "promote", title="또")
    assert code == 409 and obj["error"] == "이미 이슈가 된 대화다"
    assert _post(web, iid, "unpromote")[:1] == (200,)
    assert conn.execute("SELECT 1 FROM issue_task WHERE id=?", (iid,)).fetchone() is None


def _cli():
    path = os.path.join(ROOT, "bin", "talk-to-issue")
    spec = importlib.util.spec_from_loader("talk_to_issue_cli", importlib.machinery.SourceFileLoader("talk_to_issue_cli", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_cli_from_its_own_session_is_told_by_stdout(conn, web, _quiet, monkeypatch, tmp_path, capsys):
    iid = _chat(conn, "첫 글이다", repo="none")
    sid = "abcd1234-0000-0000-0000-000000000000"
    tracker.add_session(conn, iid, "대화", sid, "bg000001")
    body = tmp_path / "b.md"
    body.write_text("무엇을 왜 고쳤나", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_OPS", web.base)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", sid)
    for _ in range(2):                                       # 다시 불러도 된다
        assert _cli().main(["talk-to-issue", str(iid), "이슈 제목", "--body-file", str(body)]) == 0
    out = capsys.readouterr().out
    assert "합격선" in out and f"issue-scope {iid}" in out and "talk-to-issue" not in out
    assert plainchat.get(conn, iid)["promoted_told"] == 1 and _quiet == []
    row = tracker.get(conn, iid)
    assert (row["title"], row["body"], row["kind"]) == ("이슈 제목", "무엇을 왜 고쳤나", "normal")


def test_cli_on_a_worker_fills_the_places_with_its_own(conn, web, _quiet, monkeypatch, capsys):
    """작업자 PC 의 명령은 자리표시 그대로 받아(`raw`) 제 자리로 채운다. 안 보낸 명령(이 PC, 옛 판)의 답은 콘솔이 채운 글 그대로다."""
    iid = _chat(conn, "첫 글이다", repo="none")
    filled = _post(web, iid, "promote", cli="1", title="제목")[1]["text"]
    assert filled == plainchat.issue_text(conn, iid) and "{wd_bin}" not in filled
    assert _post(web, iid, "promote", cli="1", raw="1", title="제목")[1]["text"] == plainchat.issue_text(conn, iid, fill=False)
    monkeypatch.setenv("WATCHDOG_OPS", web.base)
    mine = {**prompt_pieces.paths(), "wd_bin": "/worker/bin"}
    cli = _cli()
    monkeypatch.setattr(cli.owner, "worker", lambda: True)
    monkeypatch.setattr(config, "_console_via", lambda url: None)        # 시험의 콘솔은 소켓 너머에 없다
    monkeypatch.setattr(prompt_pieces, "paths", lambda: mine)
    assert cli.main(["talk-to-issue", str(iid), "제목"]) == 0
    out = capsys.readouterr().out
    assert f"/worker/bin/issue-scope {iid}" in out and "{wd_" not in out


def test_cli_from_elsewhere_leaves_telling_to_the_console(conn, web, _quiet, monkeypatch, capsys):
    iid = _chat(conn, "첫 글이다", repo="none")
    monkeypatch.setenv("WATCHDOG_OPS", web.base)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    assert _cli().main(["talk-to-issue", str(iid), "이슈 제목"]) == 0
    assert plainchat.get(conn, iid)["promoted_told"] == 0 and _quiet == [iid]
    assert _cli().main(["talk-to-issue", "9", "제목"]) == 1 and "404" in capsys.readouterr().err
    assert _cli().main(["talk-to-issue", str(iid)]) == 2


# ── 확인 판과 머지 ──────────────────────────────────────────────────────────


def test_promote_facts_say_who_sees_it(conn):
    _team_repo(conn)
    mine, edge = _chat(conn, "첫 글", repo="mine"), _chat(conn, "첫 글", repo="edge", nonce="nonce-0002")
    a, b = plainchat.promote_facts(conn, mine), plainchat.promote_facts(conn, edge)
    assert not a["team"] and a["sentence"] == "팀원에게는 보이지 않는다."
    assert b["team"] and "이 대화의 글과 붙인 파일은 팀에 안 올라간다" in b["sentence"]
    assert len(b["points"]) == 3 and "이 목록에도" in b["points"][0] and "10초 안에" in b["points"][1]


def test_merge_refusal_names_the_commands_in_order(conn):
    _team_repo(conn)
    mine, edge = _chat(conn, "첫 글", repo="mine"), _chat(conn, "첫 글", repo="edge", nonce="nonce-0002")
    assert teamsync.merge_refusal(conn, mine, "mine") == ""
    why = teamsync.merge_refusal(conn, edge, "edge")
    assert 0 < why.index(f"talk-to-issue {edge}") < why.index(f"issue-promote-ask {edge}")
    plainchat.promote(conn, edge, "제목", now=T)
    why = teamsync.merge_refusal(conn, edge, "edge")
    assert "talk-to-issue" not in why and f"issue-promote-ask {edge}" in why


def test_pasted_ledger_does_not_wake_a_conversation(conn, monkeypatch):
    iid = _chat(conn, "이 장부 좀 봐 줘", repo="none")
    monkeypatch.setattr(batch.pan_ledger, "parse_ledger", lambda body: [{"id": 1}])
    monkeypatch.setattr(batch, "_wake_same_issue", lambda *a, **k: pytest.fail("깨웠다"))
    assert batch._resume_self(conn, iid, "a" * 40, "b", 0, "main") == ("", "")
