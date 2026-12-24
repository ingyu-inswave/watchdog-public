"""askdraft 실행층과 기록 표 `ask_draft_run`(이슈 #20494 판 3 Task 4).

한 판: 일하는 자리(분리 워크트리)를 origin 기본 브랜치에 맞추고 → 서버에서 요청을 읽고 → 첨부를 내려받고 → 읽기 전용 `claude -p`
(여기서는 대역 `runner`)를 부르고 → 답을 서버 `POST /asks/<번호>/draft` 로 넣는다. 사람이 먼저 답했으면 409 로 버린다(`dropped`).
서버는 하위 프로세스로 띄운 시험 팀 서버(`team_server.ServerProc`)이고 콘솔은 bob(받은 사람)이다."""
import json
import os
import sqlite3
import subprocess
import urllib.error
import urllib.parse
import urllib.request

import pytest

import askcard
import askdraft
import config
import defaults
import repos
import team_fixture
import teampull
import teamschema
import tracker
from team_server import ServerProc, console_site

ITEMS = [{"kind": "fact", "title": "users 표가 있나?"},
         {"kind": "person", "title": "옛 표를 지워도 되나?", "options": ["된다", "안 된다"]}]
WEB = {"kind": "web"}
_OPS = iter(range(1, 10_000))


def _op():
    return f"t4-op-{next(_OPS)}"


# ── 시험 팀 서버·bob 의 콘솔·이 PC 의 저장소 ──────────────────────────────────

@pytest.fixture
def srv(tmp_path, monkeypatch):
    s = ServerProc(tmp_path)
    console_site(tmp_path, monkeypatch, s, who="bob")
    yield s
    s.close()


@pytest.fixture
def bob(srv, tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))     # 일하는 자리·첨부 폴더를 운영 뿌리 밖에
    monkeypatch.setattr(config, "CLAUDE_RUN_LOCAL", True)
    c = tracker.connect()
    team_fixture.joined(c, login="bob", epoch=srv.epoch)
    # 시험은 동기로 돈다 — 데몬 스레드 대신 그 자리에서 run_job 을 부른다
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: askdraft.run_job(rid, runner=runner))
    yield c
    c.close()


def _git(*args, cwd=None):
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=60,
                       env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t",
                            "GIT_COMMITTER_EMAIL": "t@x"})
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path, bob):
    """origin(맨 저장소) + 이 PC 의 클론을 `edge` 로 등록·신뢰. → {"origin", "local", "seed"(origin 에 커밋을 더하는 클론)}."""
    origin, seed, local = tmp_path / "origin.git", tmp_path / "seed", tmp_path / "local"
    _git("init", "--bare", "-b", "main", str(origin))
    _git("clone", str(origin), str(seed))
    (seed / "README.md").write_text("처음\n", encoding="utf-8")
    (seed / "AGENTS.md").write_text("에이전트 안내\n", encoding="utf-8")
    _git("add", "-A", cwd=seed)
    _git("commit", "-m", "처음", cwd=seed)
    _git("push", "origin", "HEAD:main", cwd=seed)
    _git("clone", str(origin), str(local))
    if repos.get(bob, "edge") is None:
        repos.add(bob, "edge", github="example-org/edge", base="main")
    else:
        bob.execute("UPDATE repo SET base='main', enabled=1 WHERE key='edge'")
        bob.commit()
    repos.bind(bob, "edge", "local", str(local), trusted=True)
    return {"origin": origin, "local": local, "seed": seed}


def call(srv, who, method, path, body=None, *, data=None, ctype="application/json"):
    raw = json.dumps(body).encode("utf-8") if body is not None else data
    req = urllib.request.Request(srv.url + "/api/v1" + path, method=method, data=raw,
                                 headers={"Authorization": f"Bearer {srv.tokens[who]}", "Content-Type": ctype,
                                          "X-Watchdog-Epoch": srv.epoch})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def send_ask(srv, items=ITEMS, files=(), **kw):
    """alice 가 bob 에게 요청을 보낸다(첨부 `files` = [(이름, 바이트)]) → 요청(이슈) 번호."""
    body = {"to": "bob", "title": "DB 변경 네 문장 확인", "body": "select 1;", "repo": "edge", "items": items, **kw}
    code, out = call(srv, "alice", "POST", "/asks/drafts", {"op_id": _op(), **body})
    assert code == 201, out
    d = out["draft"]
    rev = d["rev"]
    for name, data in files:
        q = urllib.parse.urlencode({"op_id": _op(), "name": name, "days": "7"})
        code, out = call(srv, "alice", "POST", f"/asks/drafts/{d['id']}/files?{q}", data=data,
                         ctype="application/octet-stream")
        assert code == 201, out
        rev = out.get("draft", {}).get("rev", rev + 1)
    code, out = call(srv, "alice", "GET", f"/asks/drafts/{d['id']}")
    rev = out["draft"]["rev"]
    code, out = call(srv, "alice", "POST", f"/asks/drafts/{d['id']}/send", {"op_id": _op(), "rev": rev, "src": WEB})
    assert code == 201, out
    return out["ask"]["issue_id"]


def server_view(srv, iid, who="bob"):
    code, out = call(srv, who, "GET", f"/asks/{iid}")
    assert code == 200, out
    return out


def seqs_of(srv, iid):
    return [q["seq"] for q in server_view(srv, iid)["ask"]["questions"]]


@pytest.fixture
def ask(srv, bob, repo):
    """bob 에게 온 요청 하나 — 사본까지 받았다."""
    iid = send_ask(srv)
    teampull.pull_once(bob)
    assert tracker.is_ask(bob, iid)
    return iid


class Runner:
    """`subprocess.run` 대역 — 부른 것을 적고 정한 결과를 낸다. `check` 는 부를 때(자리·첨부가 살아 있을 때) 돈다."""

    def __init__(self, answers=None, *, rc=0, stdout=None, stderr="", check=None):
        self.calls, self.answers, self.rc, self.stdout, self.stderr, self.check = [], answers, rc, stdout, stderr, check

    def __call__(self, argv, **kw):
        self.calls.append((argv, kw))
        if self.check:
            self.check(argv, kw)
        out = self.stdout
        if out is None:
            out = json.dumps({"type": "result", "is_error": False, "total_cost_usd": 0.12, "duration_ms": 3400,
                              "structured_output": {"answers": self.answers or []}})
        return subprocess.CompletedProcess(argv, self.rc, out, self.stderr)


def fact_answer(seq, text="있다 — users 표", basis="db/schema.sql:3"):
    return {"seq": seq, "answer": text, "unsure": False, "basis": basis}


def row(conn, rid):
    return dict(conn.execute("SELECT * FROM ask_draft_run WHERE id=?", (rid,)).fetchone())


# ── 시험 ─────────────────────────────────────────────────────────────────

def test_manual_run_puts_a_draft_on_the_server(srv, bob, ask, repo):
    s1, s2 = seqs_of(srv, ask)
    run = Runner([fact_answer(s1), fact_answer(s2, "사람 물음에 끼어든 답")])
    rid = askdraft.start(bob, ask, how="manual", runner=run)
    r = row(bob, rid)
    assert r["state"] == "done", r
    assert (r["how"], r["model"], r["from_login"], r["ask_id"]) == ("manual", "sonnet", "alice", ask)
    assert r["cost_usd"] == 0.12 and r["duration_ms"] == 3400 and r["draft_rev"] == 1
    assert r["started"] and r["ended"] >= r["started"] and r["error"] == ""
    assert r["turned_at"] == bob.execute("SELECT turned_at FROM team_ask WHERE issue_id=?", (ask,)).fetchone()[0]
    (argv, kw), = run.calls
    wt = kw["cwd"]
    assert os.path.realpath(wt).startswith(os.path.realpath(os.environ["WATCHDOG_HOME"]))
    assert kw["timeout"] == askdraft.RUN_LIMIT_S
    assert argv == askdraft.build_argv("sonnet", mcp_config=askdraft.mcp_config_text(wt))   # 첨부 없으면 --add-dir 도 없다
    assert "DB 변경 네 문장 확인" in kw["input"] and "AGENTS.md" in kw["input"]          # 발사문은 stdin
    draft = server_view(srv, ask)["answer_draft"]
    got = {a["seq"]: a for a in draft["body"]["answers"]}
    assert set(got) == {s1} and got[s1]["answer"] == "있다 — users 표" and got[s1]["basis"] == "db/schema.sql:3"
    last = askdraft.last(bob, ask)
    assert last["id"] == rid and last["state"] == "done"


def _flag(argv, name):
    return argv[argv.index(name) + 1] if name in argv else None


def test_effort_is_read_when_the_session_is_called(srv, bob, ask, monkeypatch):
    """줄에 선 뒤 설정을 바꾸면 — 모델은 그 행의 것이고 effort 는 부를 때의 값이다."""
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: None)
    defaults.put(bob, "ask.draft_model", "fable")
    rid = askdraft.start(bob, ask, how="manual", runner=Runner())
    defaults.put(bob, "ask.draft_model", "sonnet")
    defaults.put(bob, "ask.draft_effort", "max")
    run = Runner([fact_answer(seqs_of(srv, ask)[0])])
    askdraft.run_job(rid, runner=run)
    (argv, kw), = run.calls
    assert (_flag(argv, "--model"), _flag(argv, "--effort"), _flag(argv, "--max-budget-usd")) == ("fable", "max", "12")
    assert kw["timeout"] == 1800 and askdraft._alive_s() == 1860        # 오래 생각하는 단계는 시한과 「도는 중」 창이 함께 는다


def test_unreadable_settings_fall_back_to_factory(srv, bob, ask, monkeypatch):
    real = defaults.get

    def get(conn, key, user=None):
        if key in ("ask.draft_model", "ask.draft_effort"):
            raise sqlite3.OperationalError("database is locked")
        return real(conn, key, user)
    monkeypatch.setattr(defaults, "get", get)
    run = Runner([fact_answer(seqs_of(srv, ask)[0])])
    rid = askdraft.start(bob, ask, how="manual", runner=run)
    assert row(bob, rid)["state"] == "done", row(bob, rid)
    (argv, _kw), = run.calls
    assert (_flag(argv, "--model"), _flag(argv, "--effort"), _flag(argv, "--max-budget-usd")) == ("sonnet", None, "3")


def test_human_answered_first_drops_the_draft(srv, bob, ask):
    s1, s2 = seqs_of(srv, ask)
    form = {"do": ["answer"], "op": ["pcA0001-rf-cccccccccccc"], "q": [str(s1), str(s2)], f"a-{s1}": ["사람이 쓴 답"],
            f"o-{s2}": ["1"], f"a-{s2}": [""]}

    def human_answers_meanwhile(argv, kw):
        code, _body, _loc = askcard.handle_post(ask, form, ("web", f"POST /issues/{ask}/ask-turn", ""))
        assert code == 303
    rid = askdraft.start(bob, ask, how="manual", runner=Runner([fact_answer(s1)], check=human_answers_meanwhile))
    r = row(bob, rid)
    assert r["state"] == "dropped" and r["draft_rev"] is None, r
    view = server_view(srv, ask)
    assert view["ask"]["state"] == "answered" and view["answer_draft"] is None
    answers = {q["seq"]: q.get("answer") for q in view["ask"]["questions"]}
    assert answers[s1] == "사람이 쓴 답"                                   # 나간 답은 그대로
    assert askdraft.last(bob, ask)["state"] == "dropped"


def test_failure_keeps_reason_and_no_draft(srv, bob, ask):
    run = Runner(rc=1, stdout=json.dumps({"is_error": True, "result": "모델이 거절"}), stderr="boom 꼬리")
    rid = askdraft.start(bob, ask, how="manual", runner=run)
    r = row(bob, rid)
    assert r["state"] == "error" and "claude 종료코드 1" in r["error"] and "boom 꼬리" in r["error"], r
    assert r["ended"] and r["draft_rev"] is None
    assert server_view(srv, ask)["answer_draft"] is None


def test_files_are_added_and_removed(srv, bob, repo):
    iid = send_ask(srv, files=[("plan.sql", b"select 42;\n"), ("../../evil name.sh", b"rm -rf /\n")])
    teampull.pull_once(bob)
    s1, _s2 = seqs_of(srv, iid)
    seen = {}

    def files_are_there(argv, kw):
        folder = argv[argv.index("--add-dir") + 1]
        seen["folder"] = folder
        seen["files"] = {n: open(os.path.join(folder, n), "rb").read() for n in os.listdir(folder)}
        seen["prompt"] = kw["input"]
    rid = askdraft.start(bob, iid, how="manual", runner=Runner([fact_answer(s1)], check=files_are_there))
    assert row(bob, rid)["state"] == "done"
    folder = seen["folder"]
    assert os.path.realpath(folder).startswith(os.path.realpath(os.environ["WATCHDOG_HOME"]))
    assert sorted(seen["files"].values()) == [b"rm -rf /\n", b"select 42;\n"]
    assert all(n.startswith("file-") and "/" not in n and ".." not in n for n in seen["files"])   # 보낸 사람이 고른 이름은 디스크에 안 쓴다
    assert "plan.sql" in seen["prompt"] and folder in seen["prompt"]
    assert not os.path.exists(folder)                                              # 끝난 뒤 폴더 없음


def test_untrusted_or_missing_repo_is_not_run(srv, bob, ask, repo):
    run = Runner()
    repos.bind(bob, "edge", "local", str(repo["local"]), trusted=False)
    path, why = askdraft.where(bob, ask)
    assert path is None and why.startswith("이 PC 에 edge 저장소가 없다")
    rid = askdraft.start(bob, ask, how="manual", runner=run)
    r = row(bob, rid)
    assert r["state"] == "error" and r["error"].startswith("이 PC 에 edge 저장소가 없다") and run.calls == []
    bob.execute("DELETE FROM executor_repo WHERE repo_key='edge'")                  # 이 PC 자리가 없다
    bob.commit()
    assert askdraft.where(bob, ask)[1].startswith("이 PC 에 edge 저장소가 없다")
    repos.bind(bob, "edge", "local", str(repo["local"]), trusted=True)
    assert askdraft.where(bob, ask) == (str(repo["local"]), "")
    askdraft.config.CLAUDE_RUN_LOCAL = False                                       # monkeypatch 가 되돌린다
    path, why = askdraft.where(bob, ask)
    assert path is None and why and run.calls == []


def test_one_at_a_time(srv, bob, ask, monkeypatch):
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: None)          # 스레드가 안 끝난 채 둔다
    first = askdraft.start(bob, ask, how="manual", runner=Runner())
    assert row(bob, first)["state"] == "running"
    assert askdraft.last(bob, ask)["state"] == "running"
    with pytest.raises(RuntimeError, match="이미 초안 세션이 돈다"):
        askdraft.start(bob, ask, how="manual", runner=Runner())
    assert bob.execute("SELECT COUNT(*) FROM ask_draft_run").fetchone()[0] == 1
    old = "2020-01-01T00:00:00"                                                    # 콘솔 재시작으로 스레드가 죽은 행
    bob.execute("UPDATE ask_draft_run SET started=? WHERE id=?", (old, first))
    bob.commit()
    last = askdraft.last(bob, ask)
    assert last["state"] == "abandoned" and last["error"] == askdraft.ABANDONED
    second = askdraft.start(bob, ask, how="manual", runner=Runner())
    assert second != first and row(bob, first)["state"] == "error" and row(bob, first)["error"] == askdraft.ABANDONED


def test_workspace_is_reset_to_origin_base(srv, bob, ask, repo):
    s1, _s2 = seqs_of(srv, ask)
    run = Runner([fact_answer(s1)])
    askdraft.start(bob, ask, how="manual", runner=run)
    wt = run.calls[0][1]["cwd"]
    assert open(os.path.join(wt, "README.md"), encoding="utf-8").read() == "처음\n"
    (open(os.path.join(wt, "README.md"), "w", encoding="utf-8")).write("손댐\n")     # 손댄 파일
    open(os.path.join(wt, "junk.txt"), "w", encoding="utf-8").write("추적 안 됨\n")  # 추적 안 된 파일
    os.makedirs(os.path.join(wt, "build"), exist_ok=True)
    open(os.path.join(wt, "build", "out.o"), "w").write("x")
    (repo["seed"] / "NEW.md").write_text("origin 에 새로\n", encoding="utf-8")       # origin 이 앞서 나간다
    _git("add", "NEW.md", cwd=repo["seed"])
    _git("commit", "-m", "새", cwd=repo["seed"])
    _git("push", "origin", "HEAD:main", cwd=repo["seed"])
    state = {}

    def look(argv, kw):
        state["cwd"] = kw["cwd"]
        state["readme"] = open(os.path.join(kw["cwd"], "README.md"), encoding="utf-8").read()
        state["names"] = sorted(os.listdir(kw["cwd"]))
        state["head"] = _git("rev-parse", "HEAD", cwd=kw["cwd"])
    askdraft.start(bob, ask, how="manual", runner=Runner([fact_answer(s1)], check=look))
    assert state["cwd"] == wt and state["readme"] == "처음\n"
    assert "junk.txt" not in state["names"] and "build" not in state["names"] and "NEW.md" in state["names"]
    assert state["head"] == _git("rev-parse", "main", cwd=repo["seed"])
    assert _git("status", "--porcelain", cwd=repo["local"]) == ""                  # 사람의 클론은 그대로다


def test_ensure_ask_adds_the_run_table_to_a_part2_console(bob):
    bob.execute("DROP TABLE ask_draft_run")                                          # 판 2 에서 합류한 콘솔
    teamschema.ensure_ask(bob)
    names = {r[0] for r in bob.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"team_ask", "ask_wait", "ask_notice", "ask_draft_run"} <= names


def test_unjoined_console_has_no_last_row():
    c = tracker.connect()
    try:
        assert askdraft.last(c, 1) is None
    finally:
        c.close()


# ── 고침 1회차: 다시 띄우기·계정 브레이크 ─────────────────────────────────────

def test_rerun_replaces_the_draft_our_console_wrote(srv, bob, ask):
    s1, _s2 = seqs_of(srv, ask)
    first = askdraft.start(bob, ask, how="manual", runner=Runner([fact_answer(s1, "첫 답")]))
    assert row(bob, first)["state"] == "done" and row(bob, first)["draft_rev"] == 1
    second = askdraft.start(bob, ask, how="manual", runner=Runner([fact_answer(s1, "다시 쓴 답")]))
    r = row(bob, second)
    assert r["state"] == "done" and r["draft_rev"] == 2, r
    draft = server_view(srv, ask)["answer_draft"]
    assert draft["rev"] == 2 and {a["seq"]: a["answer"] for a in draft["body"]["answers"]} == {s1: "다시 쓴 답"}


def test_rerun_never_overwrites_a_draft_a_person_edited(srv, bob, ask):
    s1, _s2 = seqs_of(srv, ask)
    askdraft.start(bob, ask, how="manual", runner=Runner([fact_answer(s1, "첫 답")]))
    d = server_view(srv, ask)["answer_draft"]
    code, out = call(srv, "bob", "POST", f"/asks/{ask}/draft",                    # 다른 쓰기가 초안을 고쳤다(rev 가 오른다)
                     {"op_id": _op(), "rev": d["rev"], "answers": [{"seq": s1, "answer": "사람이 고친 답"}]})
    assert code == 200 and out["draft"]["rev"] == 2, out
    rid = askdraft.start(bob, ask, how="manual", runner=Runner([fact_answer(s1, "덮으려는 답")]))
    r = row(bob, rid)
    assert r["state"] == "dropped" and r["draft_rev"] is None, r
    draft = server_view(srv, ask)["answer_draft"]
    assert draft["rev"] == 2 and {a["seq"]: a["answer"] for a in draft["body"]["answers"]} == {s1: "사람이 고친 답"}


def test_account_brake_stops_a_manual_start(srv, bob, ask, monkeypatch):
    why = "계정 여유가 없다(a1 주간 95%, 기준 90%)"
    seen = []
    monkeypatch.setattr(askdraft.launchgate, "acct_block", lambda conn, by, **kw: (seen.append(by), why)[1])
    n = bob.execute("SELECT COUNT(*) FROM ask_draft_run").fetchone()[0]
    assert askdraft.blocked_why(bob, ask) == why and seen == ["askdraft"]
    assert bob.execute("SELECT COUNT(*) FROM ask_draft_run").fetchone()[0] == n       # 판정은 행을 안 쓴다
    run = Runner()
    rid = askdraft.start(bob, ask, how="manual", runner=run)
    r = row(bob, rid)
    assert (r["state"], r["error"]) == ("error", why) and run.calls == []


def test_blocked_why_order_and_busy(srv, bob, ask, repo, monkeypatch):
    monkeypatch.setattr(askdraft.launchgate, "acct_block", lambda conn, by, **kw: "계정 여유가 없다(x)")
    repos.bind(bob, "edge", "local", str(repo["local"]), trusted=False)
    assert askdraft.blocked_why(bob, ask).startswith("이 PC 에 edge 저장소가 없다")   # 자리 까닭이 먼저
    repos.bind(bob, "edge", "local", str(repo["local"]), trusted=True)
    monkeypatch.setattr(askdraft.launchgate, "acct_block", lambda conn, by, **kw: None)
    assert askdraft.blocked_why(bob, ask) is None
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: None)
    askdraft.start(bob, ask, how="manual", runner=Runner())
    assert askdraft.blocked_why(bob, ask) == askdraft.BUSY == "이미 초안 세션이 돈다"


def test_askdraft_is_on_the_account_brake_paths():
    import launchgate
    assert "askdraft" in launchgate.ACCT_BYS


# ── 띄우는 사이 바뀐 것(최종 리뷰 I2·I3) ─────────────────────────────────────

def _read_then(monkeypatch, change):
    """서버 읽기 뒤 요청 꼴을 바꾼다 — 줄 선 사이 공이 넘어간 꼴."""
    real = askdraft.askweb.read

    def read(conn, iid):
        got = real(conn, iid)
        change(got["ask"])
        return got
    monkeypatch.setattr(askdraft.askweb, "read", read)


@pytest.mark.parametrize("change", [lambda a: a.update(state="asked_back"),
                                    lambda a: a.update(turned_at="2099-01-01T00:00:00")], ids=["asked_back", "turned_at"])
def test_a_request_no_longer_on_this_turn_is_not_run(srv, bob, ask, monkeypatch, change):
    _read_then(monkeypatch, change)
    run = Runner([fact_answer(seqs_of(srv, ask)[0])])
    rid = askdraft.start(bob, ask, how="manual", runner=run)
    r = row(bob, rid)
    assert (r["state"], r["error"]) == ("error", askdraft.NOT_THIS_TURN) and run.calls == [], r
    assert server_view(srv, ask)["answer_draft"] is None


def test_the_turn_check_reads_the_same_turned_at_as_the_copy(srv, bob, ask):
    """서버의 `turned_at` 과 사본의 것이 같은 꼴이어야 차례 검사가 제 차례를 거절하지 않는다."""
    copy = bob.execute("SELECT turned_at FROM team_ask WHERE issue_id=?", (ask,)).fetchone()[0]
    assert server_view(srv, ask)["ask"]["turned_at"] == copy


def _after_files(monkeypatch, then):
    real = askdraft.fetch_files

    def fetch(conn, iid, files, folder):
        got = real(conn, iid, files, folder)
        then()
        return got
    monkeypatch.setattr(askdraft, "fetch_files", fetch)


def test_a_long_preparation_restarts_the_clock_before_the_call(srv, bob, ask, monkeypatch):
    """자리 맞추기·첨부가 길어 연 때부터 `_alive_s()` 가 지났어도 세션 도는 동안 「중단됨」으로 읽히지 않는다 — 부르기 직전 시계를 다시 맞춘다."""
    old = (askdraft.datetime.datetime.fromisoformat(tracker._now())
           - askdraft.datetime.timedelta(seconds=askdraft._alive_s() + 30)).isoformat(timespec="seconds")
    _after_files(monkeypatch, lambda: (bob.execute("UPDATE ask_draft_run SET started=? WHERE state='running'", (old,)), bob.commit()))
    seen = []

    def check(argv, kw):
        r = bob.execute("SELECT * FROM ask_draft_run WHERE state='running'").fetchone()
        seen.append(askdraft.display_state(dict(r)))
        assert askdraft.blocked_why(bob, ask) == askdraft.BUSY        # 둘째 실행이 열리지 않는다
    rid = askdraft.start(bob, ask, how="manual", runner=Runner([fact_answer(seqs_of(srv, ask)[0])], check=check))
    assert seen == ["running"] and row(bob, rid)["state"] == "done"


def test_a_row_closed_during_preparation_is_not_called(srv, bob, ask, monkeypatch):
    _after_files(monkeypatch, lambda: (bob.execute("UPDATE ask_draft_run SET state='error', error=? WHERE state='running'",
                                                   (askdraft.ABANDONED,)), bob.commit()))
    run = Runner([fact_answer(seqs_of(srv, ask)[0])])
    rid = askdraft.start(bob, ask, how="manual", runner=run)
    assert run.calls == [] and (row(bob, rid)["state"], row(bob, rid)["error"]) == ("error", askdraft.ABANDONED)
    assert server_view(srv, ask)["answer_draft"] is None


def test_a_row_closed_during_the_call_does_not_write_to_the_server(srv, bob, ask):
    def closed_meanwhile(argv, kw):
        bob.execute("UPDATE ask_draft_run SET state='error', error=? WHERE state='running'", (askdraft.ABANDONED,))
        bob.commit()
    run = Runner([fact_answer(seqs_of(srv, ask)[0])], check=closed_meanwhile)
    rid = askdraft.start(bob, ask, how="manual", runner=run)
    r = row(bob, rid)
    assert len(run.calls) == 1 and (r["state"], r["error"], r["draft_rev"]) == ("error", askdraft.ABANDONED, None), r
    assert server_view(srv, ask)["answer_draft"] is None
