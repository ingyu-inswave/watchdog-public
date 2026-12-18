"""관제소 밖에서 연 세션(`plainoutside`, 이슈 #20544 판 2) — 후보 거르기, 마지막 답, 번호 주기, `POST /talk/open`.

기록은 `WATCHDOG_CLAUDE_PROJECTS` 임시 폴더의 파일이고 등록부는 부를 때 주는 함수다."""
import datetime as dt
import json
import os
import re
import sqlite3
import threading
import urllib.parse

import pytest

import console
import defaults
import menucount
import plainchat
import plainlist
import plainoutside as po
import plainpush
import repos
import sessguard
import sessionlist
import team_fixture
import teamrange
import teamsync
import tracker
import transcript
import transcript_data as td
from helpers import LiveConsole, hidden_row_leaks, write_session

REPO = "/srv/x/git/edge"
ASK = "배포 로그 좀 봐 줘. 어제 것부터"
_N = iter(range(1, 10_000))


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    """비밀값 규칙은 패턴만 쓴다 — 이 머신의 실제 비밀 값 파일을 시험이 읽지 않는다."""
    import teampromote
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))
    for name in ("_HEADS", "_LAST"):
        monkeypatch.setattr(po, name, {})
    monkeypatch.setattr(transcript, "_NAMES_MEMO", {})


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _now():
    return dt.datetime.now().replace(microsecond=0)


def _utc(d):
    return dt.datetime.fromtimestamp(d.timestamp(), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _loc(d):
    return d.strftime(plainchat._FMT)


def _sid(n=None):
    return f"{n or next(_N):08x}-1111-4222-8333-944455556666"


def _ask(text=ASK, *, at=None, cwd=REPO, entry="cli", bg=False, **kw):
    """사람이 친 첫 글 한 줄 — 실기록 꼴(`entrypoint`·`cwd`·`sessionKind` 가 그 줄에 있다)."""
    row = {**td.user(text, _utc(at or _now() - dt.timedelta(hours=3))), "origin": {"kind": "human"}, "cwd": cwd, "entrypoint": entry, **kw}
    return {**row, "sessionKind": "bg"} if bg else row


def _write(rows, *, sid=None, ago=None, folder=None):
    """기록 하나 → sid. `ago` 는 마지막으로 바뀐 때가 지금보다 얼마나 앞인가(기본 한 시간)."""
    sid = sid or _sid()
    cwd = next((r["cwd"] for r in rows if r.get("cwd")), REPO)
    d = os.path.join(transcript.projects_root(), folder or re.sub(r"[^A-Za-z0-9]", "-", cwd))
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, f"{sid}.jsonl")
    with open(path, "w", encoding="utf-8") as f:
        f.write(td.lines(rows))
    at = (_now() - (ago or dt.timedelta(hours=1))).timestamp()
    os.utime(path, (at, at))
    return sid


def _path(sid):
    return transcript.path_for(sid)


def _reg(*rows):
    """등록부 대역 — `(sid, 낱말, 상태)` 나 사전."""
    out = [r if isinstance(r, dict) else {"sid": r[0], "bg": r[0][:8], "kind": r[1], "status": r[2], "spare": False} for r in rows]
    return lambda: out


def _sids(conn, **kw):
    return [o.sid for o in po.found(conn, kw.pop("registry", _reg()), **kw)]


def _chats(conn):
    return [r["id"] for r in conn.execute("SELECT id FROM issue WHERE kind='chat' ORDER BY id")]


# ── 찾기 ────────────────────────────────────────────────────────────────────

def test_found_fields_and_order(conn):
    old, new = _now() - dt.timedelta(days=2), _now() - dt.timedelta(hours=3)
    term = _write([_ask(at=old)], ago=dt.timedelta(days=1))
    bg = _write([_ask("폴더 정리해 줘", at=new, bg=True)])
    got = po.found(conn, _reg((term, "interactive", "idle"), (bg, "bg", "busy")))
    assert [o.sid for o in got] == [bg, term]                                           # 기록이 새것부터
    b, t = got
    assert (t.title, t.text, t.kind, t.cwd, t.live, t.busy) == ("배포 로그 좀 봐 줘.", ASK, "term", REPO, True, False)
    assert (b.kind, b.live, b.busy) == ("bg", False, True)                              # 켜져 있어도 터미널이 아니다
    assert t.started == _loc(old) and t.at == _loc(dt.datetime.fromtimestamp(os.stat(t.path).st_mtime))


WORK = [os.path.expanduser(p) for p in ("~/.claude/jobs/ab12cd34", "~/.cache/i1", "~/.watchdog/no-repo")] + [
    "/tmp", "/tmp/x", REPO + "/.claude/worktrees/i7-x", REPO + "/.worktrees/i7"]
DROPPED = {
    "claude -p": [_ask(entry="sdk-cli")],
    "사람 글이 없다": [{**_ask(), "isMeta": True}],
    "다른 세션이 보낸 글뿐이다": [{**_ask(), "origin": {"kind": "peer"}}],
    "터미널 명령뿐이다": [{**_ask("<command-name>/model</command-name>\n<command-args>opus</command-args>"), "origin": None}],
    "다른 세션이 띄웠다": [{"type": "derived-from", "sessions": [{"type": "claude_code_session", "id": "x", "via": "launch"}]}, _ask()],
    "이어달리기": [_ask("이 세션은 bg 세션 d34658da(「그림 4」)에서 이어달리기로 떴다.")],
    "영어 이어달리기": [_ask("You were launched by the previous session (job 5d5246e5) at the user's request")],
    "다른 관제소의 이슈 세션": [_ask("관제소 이슈 #2013 「감시 잡 켜기」 처리.\n\n본문")],
    "다른 관제소의 대화": [_ask(f"암호말이 뭐야?\n\n{plainchat.TAIL_HEAD}\n1. 이것은 이슈가 아니라 대화다")],
    **{f"작업 폴더 {d}": [_ask(cwd=d)] for d in WORK}}


@pytest.mark.parametrize("why", DROPPED)
def test_dropped(conn, why):
    keep, gone = _write([_ask()]), _write(DROPPED[why])
    assert _sids(conn) == [keep]
    with pytest.raises(plainchat.Refused):
        po.adopt(conn, gone, _reg())
    assert _chats(conn) == [] and not po.can(conn, gone, _reg()) and po.can(conn, keep, _reg())


KEPT = {
    "이슈 번호로 시작하는 사람 글": [_ask("관제소 이슈 #12 봐 줘")],
    "발사문을 붙여 물은 글": [_ask("이 발사문 어때?\n관제소 이슈 #12 「제목」 처리.")],
    "작업 폴더와 이름만 닮은 폴더": [_ask(cwd="/tmpfoo/x")],
    "세션이 연 tmux 에서 사람이 연 터미널": [{"type": "derived-from", "sessions": [{"via": "subprocess"}]}, _ask()],
    "명령 뒤에 글을 썼다": [{**_ask("<command-name>/model</command-name>"), "origin": None}, _ask()]}


@pytest.mark.parametrize("why", KEPT)
def test_kept(conn, why):
    sid = _write(KEPT[why])
    assert _sids(conn) == [sid]


def test_skill_call_is_the_human_text(conn):
    _write([_ask("<command-message>handoff</command-message>\n<command-name>/handoff</command-name>\n<command-args>resume</command-args>")])
    assert po.found(conn, _reg())[0].text == "/handoff resume"


def test_old_records_are_dropped(conn):
    sid = _write([_ask()], ago=dt.timedelta(days=po.DAYS, minutes=5))
    edge = _write([_ask()], ago=dt.timedelta(days=po.DAYS, minutes=-5))
    assert _sids(conn) == [edge]
    with pytest.raises(plainchat.Refused):
        po.adopt(conn, sid, _reg())


def test_known_sessions_are_dropped(conn):
    by_sid, by_bg, launched, free = (_write([_ask()]) for _ in range(4))
    iid = tracker.create(conn, "보통", size="S")
    tracker.add_session(conn, iid, "a", by_sid, "ffffffff")
    tracker.add_session(conn, iid, "b", "", by_bg[:8])
    tracker.bg_launch_add(conn, launched[:8])
    assert _sids(conn) == [free]
    with pytest.raises(plainchat.Refused):              # 배치가 띄운 세션은 붙은 이슈가 없어도 우리 것이다
        po.adopt(conn, launched, _reg())


def test_spare_is_dropped_until_it_has_a_job(conn, monkeypatch):
    sid = _write([_ask(bg=True)])
    row = {"sid": sid, "bg": sid[:8], "kind": "bg", "status": "idle", "spare": True}
    assert _sids(conn, registry=_reg(row)) == []
    monkeypatch.setattr(sessionlist, "job_state", lambda bg: {"state": "working"})
    assert _sids(conn, registry=_reg(row)) == [sid]


def test_setting(conn, monkeypatch):
    term, bg = _write([_ask()]), _write([_ask(bg=True)], ago=dt.timedelta(hours=2))
    assert _sids(conn) == [term, bg]
    tracker.setting_set(conn, "chat.outside", "term")
    assert _sids(conn) == [term]
    tracker.setting_set(conn, "chat.outside", "off")
    monkeypatch.setattr(po, "_files", lambda: pytest.fail("껐는데 기록을 훑는다"))
    assert po.found(conn, _reg()) == []
    assert po.adopt(conn, bg, _reg()) in _chats(conn)           # 이미 그려 둔 화면의 누름은 받는다


def test_registry_failure_keeps_the_list(conn):
    sid = _write([_ask()])

    def broken():
        raise sessguard.RegistryError("x")
    got = po.found(conn, broken)
    assert [(o.sid, o.live, o.busy) for o in got] == [(sid, False, False)]
    assert po.adopt(conn, sid, broken)


def test_secret_title_is_stable_and_textless(conn):
    at = _now() - dt.timedelta(hours=3)
    sid = _write([_ask("비밀번호는 pass" + "word=Abcd1234efgh 야", at=at)])
    title = po.found(conn, _reg())[0].title
    assert title == f"{plainchat.NEW} {at:%m-%d %H:%M}"          # 볼 때의 시각이 아니다
    assert plainchat.get(conn, po.adopt(conn, sid, _reg()))["title"] == title


def test_first_text_past_the_head(conn):
    """스킬 목록 첨부 한 줄이 64KB 를 넘으면 사람의 첫 글이 그 뒤에 있다."""
    big = {"type": "attachment", "entrypoint": "cli", "cwd": REPO, "attachment": {"type": "skill_listing", "content": "가" * po.HEAD_BYTES}}
    sid = _write([{"type": "attachment", "entrypoint": "cli", "cwd": REPO}, big, _ask()])
    assert _sids(conn) == [sid]


def test_head_is_read_once_after_the_first_text(conn, monkeypatch):
    sid, empty = _write([_ask()]), _write([{**_ask(), "isMeta": True}])
    assert _sids(conn) == [sid]
    read, real = [], po._read_head
    monkeypatch.setattr(po, "_read_head", lambda p, n: read.append(p) or real(p, n))
    with open(_path(sid), "a", encoding="utf-8") as f:
        f.write(td.lines([td.answer("봤다")]))
    assert _sids(conn) == [sid] and read == []
    with open(_path(empty), "a", encoding="utf-8") as f:         # 막 뜬 세션에 첫 글이 들어왔다
        f.write(td.lines([_ask("이제 쓴다")]))
    assert set(_sids(conn)) == {sid, empty} and read == [_path(empty)]


def test_home_folder_wins_over_an_earlier_cd(conn):
    sid = _write([{"type": "attachment", "entrypoint": "cli", "cwd": "/tmp/x"}, _ask()], folder="-srv-x-git-edge")
    assert po.found(conn, _reg())[0].cwd == REPO == transcript.home_cwd(sid)


def test_last_answer_is_remembered_by_mtime(conn, monkeypatch):
    sid = _write([_ask(), td.answer("처음 답")])
    out = po.found(conn, _reg())[0]
    assert po.last(out) == "처음 답"
    real = transcript.tail_rows
    monkeypatch.setattr(transcript, "tail_rows", lambda *a: pytest.fail("그대로인 기록을 다시 읽는다"))
    assert po.last(out) == "처음 답"
    monkeypatch.setattr(transcript, "tail_rows", real)
    _write([_ask(), td.answer("다음 답")], sid=sid, ago=dt.timedelta(minutes=1))
    assert po.last(out) == "다음 답"
    monkeypatch.setattr(po, "LAST_KEPT", 2)
    for _ in range(4):
        _write([_ask(), td.answer("답")])
    for o in po.found(conn, _reg()):
        po.last(o)
    assert len(po._LAST) <= 2


# ── 번호 주기 ───────────────────────────────────────────────────────────────

def test_adopt(conn):
    began, end = _now() - dt.timedelta(days=2), _now() - dt.timedelta(days=1)
    sid = _write([_ask(at=began), td.answer("로그에 이상 없다", _utc(end)), td.turn_end(_utc(end))], ago=dt.timedelta(days=1) - dt.timedelta(minutes=1))
    out = po.found(conn, _reg())[0]
    iid = po.adopt(conn, sid, _reg())
    row = plainchat.get(conn, iid)
    assert (row["title"], row["body"], row["kind"], row["nonce"]) == (out.title, ASK, "chat", "out:" + sid)
    assert row["created"] == _loc(began) and row["read_at"] >= _loc(_now() - dt.timedelta(minutes=1))
    assert (row["last_who"], row["last_text"], row["turn"], row["turn_at"]) == ("ai", "로그에 이상 없다", "done", _loc(end))
    s, = tracker.sessions_for(conn, iid)
    assert (s["claude_sid"], s["bg_id"], s["origin"], s["created"]) == (sid, sid[:8], "attach", _loc(began))
    assert not plainchat.restarted(conn, iid)                              # 「앞 대화는 지워졌다」가 안 선다
    assert plainlist._at(plainlist._rows(conn)[0], {}) == out.at           # 누르기 전과 같은 자리다
    assert plainlist.marks(conn) == ([], [])                               # 열기 전의 답은 「새 답」이 아니다
    assert _sids(conn) == [] and po.can(conn, sid, _reg())
    assert po.adopt(conn, sid, _reg()) == iid and _chats(conn) == [iid]


def test_key_never_collides_with_a_screen_key(conn):
    """`plainchat.create` 는 열쇠 꼴을 재지 않는다(재는 것은 `handle_new`) — 재기 시작하면 이 길이 막힌다."""
    key = po.KEY_HEAD + _sid()
    assert not plainchat.NONCE_RE.fullmatch(key)
    iid, new = plainchat.create(conn, "글", repo="none", nonce=key)
    assert new and plainchat.create(conn, "글", repo="none", nonce=key) == (iid, False)


def test_two_threads_one_number(conn):
    sid, got, gate = _write([_ask()]), [], threading.Barrier(2)

    def go():
        c = tracker.connect()
        try:
            gate.wait()
            got.append(po.adopt(c, sid, _reg()))
        finally:
            c.close()
    ts = [threading.Thread(target=go) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert len(got) == 2 and set(got) == set(_chats(conn)) and len(_chats(conn)) == 1
    assert conn.execute("SELECT COUNT(*) FROM issue_session").fetchone()[0] == 1


@pytest.mark.parametrize("bad", ["", None, "x", "../../etc/passwd", "*", _sid(1)[:-1], _sid(1).upper().replace("1", "G")])
def test_bad_sid(conn, bad):
    with pytest.raises(plainchat.Refused) as e:
        po.adopt(conn, bad, _reg())
    assert e.value.code == 400 and not po.can(conn, bad, _reg())


def test_unknown_sid(conn):
    with pytest.raises(plainchat.Refused) as e:
        po.adopt(conn, _sid(), _reg())
    assert e.value.code == 404 and _chats(conn) == []


def test_session_of_an_issue_gives_that_issue(conn):
    sid = _write([_ask()])
    by_commit, mine = tracker.create(conn, "커밋", size="S"), tracker.create(conn, "보통", size="S")
    meta = {"sid": sid, "name": "x", "started": _loc(_now())}
    tracker.attach_session(conn, by_commit, sid[:8], meta, origin="commit")
    assert po.adopt(conn, sid, _reg()) == by_commit
    tracker.attach_session(conn, mine, sid[:8], meta)
    assert po.adopt(conn, sid, _reg()) == mine and _chats(conn) == []


@pytest.mark.parametrize("fail", ["none", "error"])
def test_failed_attach_leaves_nothing(conn, monkeypatch, fail):
    sid, real = _write([_ask()]), tracker.attach_session

    def attach(*a, **kw):
        if fail == "error":
            raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "attach_session", attach)
    with pytest.raises((plainchat.Refused, sqlite3.Error)):
        po.adopt(conn, sid, _reg())
    assert _chats(conn) == [] and conn.execute("SELECT COUNT(*) FROM plain_chat").fetchone()[0] == 0
    monkeypatch.setattr(tracker, "attach_session", real)
    assert po.adopt(conn, sid, _reg()) in _chats(conn)


def test_interrupted_adopt_is_finished_by_the_next_press(conn):
    """콘솔이 만들기와 붙이기 사이에 죽었다 — 세션 없는 번호를 그대로 돌려주지 않고 마저 붙인다."""
    sid = _write([_ask()])
    half, _new = plainchat.create(conn, ASK, repo="none", nonce=po.KEY_HEAD + sid)
    plainchat._set(conn, half, fail_kind="glitch", fail_text="세션이 안 떴다")      # 10초 점검이 그 사이 적은 것
    assert po.adopt(conn, sid, _reg()) == half and len(tracker.sessions_for(conn, half)) == 1
    assert plainchat.get(conn, half)["fail_kind"] == ""


def test_opening_does_not_ring_the_phone(conn, monkeypatch):
    """물음으로 끝난 세션을 열어도 「답을 기다린다」가 울리지 않는다 — 누른 사람이 보고 있다."""
    sid = _write([_ask(), td.tool_use("AskUserQuestion", inp={"questions": [{"question": "어느 쪽?", "options": []}]},
                                      ts=_utc(_now() - dt.timedelta(hours=1)))])
    iid = po.adopt(conn, sid, _reg((sid, "interactive", "waiting")))
    row = plainchat.get(conn, iid)
    assert row["turn"] == "wait" and row["pushed_at"] == plainpush._event(row)[1]


def test_repo_from_folder(conn):
    conn.execute("INSERT INTO repo(key, label, github, base, enabled, created, updated) VALUES('edge','edge','','main',1,'t','t')")
    conn.commit()
    repos.bind(conn, "edge", "local", REPO)
    inside, outside = _write([_ask(cwd=REPO + "/sub")]), _write([_ask(cwd="/srv/x/other")])
    nowhere = _write([{k: v for k, v in _ask().items() if k != "cwd"}], folder="-x")
    tags = [plainchat.get(conn, po.adopt(conn, s, _reg()))["tags"] for s in (inside, outside, nowhere)]
    assert tags == ["repo:edge", "repo:none", "repo:none"]


# ── 새지 않는다 ─────────────────────────────────────────────────────────────

def test_adopted_chat_is_hidden_from_issue_screens(conn):
    iid = po.adopt(conn, _write([_ask()]), _reg())
    assert tracker.get(conn, iid)["kind"] == "chat" and tracker.undated_open_count(conn) == 0
    assert conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0] == 0
    assert hidden_row_leaks(conn, "chat") == ([], [])


def test_team_repo_session_stays_home(conn, monkeypatch):
    team_fixture.joined(conn)
    monkeypatch.setattr(repos, "dir_scope", lambda c, cwd: "edge")
    conn.execute("INSERT INTO repo(key, label, github, base, enabled, team, created, updated)"
                 " VALUES('edge', 'edge', 'org/edge', 'main', 1, 1, 't', 't')")
    conn.commit()
    api = team_fixture.FakeApi(monkeypatch)
    iid = po.adopt(conn, _write([_ask()]), _reg())
    assert plainchat.get(conn, iid)["tags"] == "repo:edge"
    assert api.calls == [] and not teamrange.is_team_id(conn, "issue", iid) and teamsync.judge_issue(conn, iid) is False
    assert conn.execute("SELECT COUNT(*) FROM team_pending").fetchone()[0] == 0


# ── 설정과 주소 ─────────────────────────────────────────────────────────────

def test_setting_spec():
    s = next(x for x in defaults.SPECS if x.key == "chat.outside")
    assert (s.label, s.default, [o[0] for o in s.options]) == ("관제소 밖에서 연 세션", "both", ["both", "term", "off"])
    assert "30일" in s.help and "시험으로 띄운" in s.help


def _open(c, sid, *, token="tok", accept="*/*"):
    body = urllib.parse.urlencode({"token": token, "sid": sid}).encode()
    return c.request("POST", "/talk/open", {"Content-Type": "application/x-www-form-urlencoded", "Accept": accept}, body)


def test_route(conn, monkeypatch, tmp_path):
    r = console.POST_ROUTES.resolve("POST", "/talk/open")
    assert (r.auth, r.body, r.resp, r.name) == ("field", "form", "json", "/talk/open")
    assert not plainchat.is_op_path("/talk/open")
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(sessguard, "proc_start", {4242: "100"}.get)
    sid, html = _write([_ask()]), "text/html,application/xhtml+xml"
    write_session(str(tmp_path / "sessions"), sid)
    with LiveConsole() as c:
        for accept in ("*/*", html):
            assert _open(c, sid, token="x", accept=accept)[0] == 403
        assert _chats(conn) == []
        code, _h, body = _open(c, sid)
        iid, = _chats(conn)
        assert (code, json.loads(body)) == (200, {"ok": True, "id": iid, "loc": f"/talk/{iid}"})
        code, head, _b = _open(c, sid, accept=html)
        assert (code, head["location"]) == (303, f"/talk/{iid}") and _chats(conn) == [iid]
        code, _h, body = _open(c, _sid())
        assert code == 404 and json.loads(body)["ok"] is False
        code, head, body = _open(c, "x", accept=html)
        assert code == 400 and "text/html" in head["content-type"] and "세션 번호 꼴이 아니다" in body
        assert c.get("/talk/open")[0] == 404                             # 여는 것은 POST 뿐이다
    assert _chats(conn) == [iid]
