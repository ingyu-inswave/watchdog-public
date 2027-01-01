"""통화 중에 부르는 읽기 도구 서버(`call_look`, 이슈 #20871 설계 4.3)."""
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import time

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CORE = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _CORE)
import call_look  # noqa: E402
import call_world  # noqa: E402
import config  # noqa: E402
import indexer  # noqa: E402
import search  # noqa: E402
import secretgate  # noqa: E402
import tracker  # noqa: E402
from tests.helpers import new_issue  # noqa: E402

SID = "11111111-2222-3333-4444-555555555555"
TOKEN = "ghp_" + "a1B2c3D4e5F6" * 3                      # 글자 그대로 적으면 이 파일이 비밀값 검사에 걸린다
KEY = "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\nQyNTUxOQAAACBkeylinetwo\n-----END " + "OPENSSH PRIVATE KEY-----"
UNSEEN = "지금은 안 보인다(없다는 뜻이 아니다): "


def _transcript(root, sid, *said, mid):
    d = root / "p"
    d.mkdir(parents=True, exist_ok=True)
    at = "2027-01-01T01:00:00Z"
    rows = [{"type": "user", "uuid": "u", "timestamp": at, "promptId": "p", "turnPromptId": "p", "message": {"role": "user", "content": "해 줘"}}]
    rows += [{"type": "assistant", "uuid": f"a{i}", "timestamp": at, "message": {"role": "assistant", "content": [{"type": "text", "text": t}]}}
             for i, t in enumerate(said)]
    rows.append({"type": "queue-operation", "operation": "remove", "reason": "absorbed_mid_turn", "timestamp": at,
                 "content": f"[관제소 이슈 #1 대화 {mid} · 10:00] 콘솔에서 친 글"})
    rows.append({"type": "system", "subtype": "turn_duration", "uuid": "s", "timestamp": at, "durationMs": 1})
    (d / f"{sid}.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))


class Site:
    """도구가 읽을 것 한 벌 — DB, 본문 색인, 세션 기록, 통화 폴더."""

    def __init__(self, tmp_path, monkeypatch):
        self.home, self.projects, self.folder = tmp_path / "home", tmp_path / "projects", tmp_path / "wdlook-t"
        self.home.mkdir()
        self.folder.mkdir()
        monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(self.projects))
        conn = tracker.connect()
        try:
            self.iid = new_issue(conn, "통화 화면 만들기", body=f"화면을 새로 만든다\ntoken={TOKEN}\n셋째 줄 수박")
            tracker.add_decision(conn, self.iid, title="시안 고르기", body="b", options=["가", "나"])
            did = tracker.add_decision(conn, self.iid, title="날짜 고르기", body="b", options=["오늘"])
            tracker.answer_decision(conn, did, answer="내일로", by="user")
            tracker.add_log(conn, self.iid, f"열쇠를 적었다\n{KEY}\n참외를 심었다")
            tracker.add_log(conn, self.iid, f"ghp 는 {TOKEN} 이다")
            tracker.add_log(conn, self.iid, "멜론을 적은 평범한 기록이다")
            rid = tracker.merge_req_create(conn, self.iid, "worktree-x", "초록")
            tracker.merge_req_mark(conn, rid, "failed", "게이트")
            tracker.add_session(conn, self.iid, "t", claude_sid=SID, bg_id=SID[:8])
            conn.execute("INSERT INTO issue_session_chat(issue_id, sid, mid, mode, text, state, created, updated)"
                         " VALUES(?, ?, 'cabcd1234', 'live', ?, 'sent', '2027', '2027')", (self.iid, SID, f"콘솔에서 친 글\nsecret = {TOKEN}"))
            conn.commit()
        finally:
            conn.close()
        _transcript(self.projects, SID, f"화면을 고쳤어요\npassword: {TOKEN}\n시험은 아직이에요", mid="cabcd1234")
        assert indexer.sync_once(["tracker", "reports"]).get("sources")
        self.world(live=[{"sid": SID, "status": "busy", "status_at": 0, "waiting_for": "", "bg": SID[:8]}])

    def world(self, *, live=None, at=None, groups=True):
        g = {k: {"n": 0, "rows": []} for k in call_world.GROUPS}
        g["run"] = {"n": 13, "rows": [{"iid": self.iid, "title": "통화 화면 만들기", "when": "5분", "fact": "시험 도는 중"}]}
        (self.folder / "world.json").write_text(json.dumps(
            {"at": time.time() if at is None else at, "groups": g if groups else None, "live": live}, ensure_ascii=False))

    def env(self):
        return {"WATCHDOG_HOME": str(self.home), "WATCHDOG_TRACKER_DB": tracker.DB_PATH, "WATCHDOG_SEARCH_DIR": config.SEARCH_DIR,
                "WATCHDOG_CLAUDE_PROJECTS": str(self.projects)}


@pytest.fixture
def site(tmp_path, monkeypatch):
    return Site(tmp_path, monkeypatch)


class Server:
    def __init__(self, site, monkeypatch):
        for k, v in site.env().items():
            monkeypatch.setenv(k, v)
        cfg = call_look.server(str(site.folder))["mcpServers"]["console"]
        self.p = subprocess.Popen([cfg["command"], *cfg["args"]], env={**os.environ, **cfg["env"]}, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.n = 0

    def rpc(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}) + "\n")
        self.p.stdin.flush()
        got = json.loads(self.p.stdout.readline())
        assert got["id"] == self.n
        return got["result"]

    def tool(self, name, **args):
        got = self.rpc("tools/call", {"name": name, "arguments": args})
        return got["content"][0]["text"], got["isError"]

    def close(self):
        self.p.stdin.close()
        self.p.wait(10)


@pytest.fixture
def server(site, monkeypatch):
    s = Server(site, monkeypatch)
    yield s
    s.close()


def _every_call(site, server):
    calls = [("issues", {"which": w}) for w in ("waiting_for_person", "working", "scheduled", "not_started", "finished")]
    calls += [("issue", {"no": site.iid, "part": p}) for p in ("now", "decisions", "logs", "talk")]
    calls += [("find", {"words": "화면"}), ("find", {"words": str(site.iid)}), ("queue", {})]
    return {(n, json.dumps(a)): server.tool(n, **a) for n, a in calls}


def test_the_server_lists_exactly_four_read_only_tools(server):
    assert server.rpc("initialize", {"protocolVersion": "2025-06-18"})["protocolVersion"] == "2025-06-18"
    tools = server.rpc("tools/list")["tools"]
    assert [t["name"] for t in tools] == ["issues", "issue", "find", "queue"] == list(call_look.SHOWN)
    assert all(t["annotations"] == {"readOnlyHint": True} and t["description"] and t["inputSchema"]["type"] == "object" for t in tools)
    assert tools[0]["inputSchema"]["properties"]["which"]["enum"] == ["waiting_for_person", "working", "scheduled", "not_started", "finished"]
    assert tools[1]["inputSchema"]["required"] == ["no"]


def test_each_tool_answers(site, server):
    got = _every_call(site, server)
    assert not [k for k, (text, err) in got.items() if err], got
    run = server.tool("issues", which="working")[0]
    assert run.startswith("처리 중 13건\n") and f"#{site.iid} 통화 화면 만들기 | 5분 | 시험 도는 중" in run and "(앞의 1건만" in run
    assert server.tool("issues", which="scheduled")[0] == "없다. 이슈 목록의 「예약」 묶음을 봤다."
    now = server.tool("issue", no=site.iid)[0]
    assert f"#{site.iid} 통화 화면 만들기 (열림)" in now and "일하는 중" in now and "화면을 고쳤어요" in now
    assert "시안 고르기" in now and "머지 실패(" in now and "최근 기록: " in now and "세션" not in now
    decisions = server.tool("issue", no=site.iid, part="decisions")[0]
    assert "날짜 고르기 → 내일로" in decisions and "시안 고르기 → (답 기다리는 중)" in decisions
    talk = server.tool("issue", no=site.iid, part="talk")[0]
    assert "사람: 해 줘" in talk and "답: 화면을 고쳤어요" in talk and "사람: 콘솔에서 친 글" in talk
    found = server.tool("find", words="화면")[0]
    assert f"#{site.iid} 통화 화면 만들기" in found and "/issues/" not in found and f"{site.iid} {site.iid} " not in found
    assert "평범한 기록이다" in server.tool("find", words="멜론")[0]
    assert f"#{site.iid} 머지 실패" in server.tool("queue")[0]


def test_lines_that_look_like_secrets_are_dropped_whole(site, server):
    now = server.tool("issue", no=site.iid)[0]
    logs = server.tool("issue", no=site.iid, part="logs")[0]
    talk = server.tool("issue", no=site.iid, part="talk")[0]
    found = [server.tool("find", words=w)[0] for w in ("수박", "참외", "화면")]
    everything = "\n".join((now, logs, talk, *found))
    assert f"#{site.iid} 통화 화면 만들기" in found[0] and f"#{site.iid} " in found[1]          # 비밀값이 든 글은 발췌 없이 제목만
    for bad in (TOKEN, TOKEN[:12], "b3BlbnNz", "keylinetwo", "PRIVATE KEY", "ghp"):
        assert bad not in everything, bad
    assert "화면을 새로 만든다 셋째 줄 수박" in now
    assert "열쇠를 적었다 참외를 심었다" in logs
    assert "화면을 고쳤어요 시험은 아직이에요" in talk


def _snapshot(*roots):
    """파일마다 (크기, mtime, 내용 해시). `-shm` 은 SQLite 가 읽는 이들끼리 나누는 색인이라 읽기만 해도 바뀐다 — 그것만 뺀다."""
    out = {}
    for root in roots:
        for d, _, names in os.walk(root):
            for name in names:
                if name.endswith("-shm"):
                    continue
                path = os.path.join(d, name)
                st = os.stat(path)
                with open(path, "rb") as f:
                    out[path] = (st.st_size, st.st_mtime_ns, hashlib.sha256(f.read()).hexdigest())
    return out


@pytest.mark.parametrize("held", (True, False), ids=("콘솔이_연_DB", "아무도_안_연_DB"))
def test_calling_every_tool_changes_no_file(site, tmp_path, monkeypatch, held):
    """읽는 연결도 WAL DB 에 `-wal` 이 없으면 빈 것을 만들고 못 지운다. 그 빈 파일만 새로 생겨도 된다."""
    if not held:                                    # 곁 파일이 없는 사본
        (tmp_path / "copy").mkdir()
        src, dst = sqlite3.connect(tracker.DB_PATH), sqlite3.connect(tmp_path / "copy" / "t.db")
        src.backup(dst)
        src.close()
        dst.close()
        monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "copy" / "t.db"))
        assert not os.path.exists(tracker.DB_PATH + "-wal")
    keep = tracker.connect() if held else None
    try:
        before = _snapshot(tmp_path)
        assert not held or before[tracker.DB_PATH + "-wal"]
        server = Server(site, monkeypatch)
        got = _every_call(site, server)
        server.close()
        after = _snapshot(tmp_path)
    finally:
        if keep:
            keep.close()
    assert not [t for t, err in got.values() if err]
    assert {p: v for p, v in after.items() if p in before} == before
    new = {p: after[p][0] for p in set(after) - set(before)}
    assert all(p.endswith("-wal") and size == 0 for p, size in new.items()), new


def test_a_write_connection_opened_by_any_module_fails_in_the_server_process(site):
    code = ("import io, sys\nsys.path.insert(0, sys.argv[1])\nimport call_look\nsys.stdin = io.StringIO('')\ncall_look.main(sys.argv[2])\n"
            "import tracker\nfor opener in (tracker.connect, tracker.connect_plain):\n"
            "    try:\n        opener().execute(\"UPDATE issue SET title='x'\")\n"
            "    except Exception as e:\n        print(e, file=sys.stderr)\n")
    got = subprocess.run([sys.executable, "-c", code, _PLUGIN, str(site.folder)], env={**os.environ, **site.env()}, capture_output=True,
                         text=True, timeout=30)
    assert got.stderr.count("readonly database") == 2, got.stderr


def test_what_could_not_be_read_is_not_said_to_be_absent(site, server, monkeypatch):
    assert server.tool("issue", no=999999) == ("없다. 트래커에서 #999999 를 찾았다.", False)
    assert server.tool("find", words="두리안파파야") == (
        "없다. 이슈, 이슈 기록, 프로젝트, 리포트에서 「두리안파파야」 을 찾았다. 회의록과 메모는 여기서 안 보여 못 찾아봤다.", False)
    for break_world in (lambda: site.world(at=time.time() - 181), lambda: site.world(groups=False), lambda: (site.folder / "world.json").unlink()):
        break_world()
        assert server.tool("issues", which="working") == (UNSEEN + "목록", True)
    assert "알 수 없" in server.tool("issue", no=site.iid)[0]          # 산 목록이 없어도 이슈는 읽는다
    os.unlink(os.path.join(config.SEARCH_DIR, "search.db"))
    assert server.tool("find", words="화면") == (UNSEEN + "색인", True)
    with open(os.path.join(config.SEARCH_DIR, "search.db"), "w") as f:
        f.write("깨진 파일" * 100)
    assert server.tool("find", words="화면") == (UNSEEN + "색인", True)
    assert server.tool("issues", which="그런 것 없음") == (UNSEEN + "KeyError", True)


def test_a_record_that_cannot_be_found_is_not_said_to_be_empty(site, server):
    conn = tracker.connect()
    try:
        none, lost = new_issue(conn, "아직"), new_issue(conn, "기록 잃음")
        tracker.add_session(conn, lost, "t", claude_sid="99999999-2222-3333-4444-555555555555", bg_id="99999999")
        conn.commit()
    finally:
        conn.close()
    for part in ("now", "talk"):
        assert server.tool("issue", no=lost, part=part) == (UNSEEN + "기록", True), part
    assert "아직 시작 안 함" in server.tool("issue", no=none)[0] and server.tool("issue", no=none, part="talk")[0].startswith("없다.")


def test_a_slow_tool_says_it_could_not_read(monkeypatch):
    monkeypatch.setattr(call_look, "TOOL_S", 0.05)
    monkeypatch.setitem(call_look._TOOLS, "queue", (lambda folder: time.sleep(1) or ["늦은 답"], "d", {}))
    began = time.monotonic()
    assert call_look.call("x", "queue", {}) == (UNSEEN + "시간초과", True)
    assert time.monotonic() - began < 0.5


def test_a_long_answer_is_cut_and_the_talk_keeps_its_end(monkeypatch):
    monkeypatch.setitem(call_look._TOOLS, "queue", (lambda folder: [f"줄{i}" for i in range(3000)], "d", {}))
    monkeypatch.setitem(call_look._TOOLS, "issue", (lambda folder, no, part: [f"줄{i}" for i in range(3000)], "d", {}))
    head = call_look.call("x", "queue", {})[0]
    tail = call_look.call("x", "issue", {"no": 1, "part": "talk"})[0]
    assert len(head) == len(tail) == call_look.CAP == 5000
    assert head.startswith("줄0\n") and tail.endswith("줄2999")


def test_the_config_passes_only_the_places_the_console_uses(monkeypatch):
    for k in ("WATCHDOG_HOME", "WATCHDOG_TREE", "WATCHDOG_PLUGINS", "WATCHDOG_SEARCH_DIR"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("WATCHDOG_TREE", "/t")
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", "/d.db")
    monkeypatch.setenv("WATCHDOG_PLUGIN_PATH", "/p")
    monkeypatch.setenv("WATCHDOG_TOKEN_FILE", "/secret")
    got = call_look.server("/f")
    assert list(got["mcpServers"]) == ["console"]
    one = got["mcpServers"]["console"]
    assert one["command"] == sys.executable and one["args"] == [os.path.join(_PLUGIN, "call_look.py"), "/f"]
    assert one["env"] == {"WATCHDOG_TREE": "/t", "WATCHDOG_TRACKER_DB": "/d.db", "WATCHDOG_PLUGIN_PATH": "/p"}


def test_the_kinds_find_speaks_of_are_the_kinds_the_server_process_searches(site):
    """`find` 의 설명과 빈 답이 적은 갈래 — 도구 프로세스가 플러그인의 갈래를 싣게 되면 두 글을 함께 고친다."""
    code = ("import io, sys\nsys.path.insert(0, sys.argv[1])\nimport call_look\nsys.stdin = io.StringIO('')\ncall_look.main(sys.argv[2])\n"
            "import search, textindex\nsearch.search_all('x', code=False)\nprint(textindex.console_kinds(), file=sys.stderr)\n")
    got = subprocess.run([sys.executable, "-c", code, _PLUGIN, str(site.folder)], env={**os.environ, **site.env()}, capture_output=True,
                         text=True, timeout=30)
    assert got.stderr.strip() == "('issue', 'log', 'project', 'report')", got.stderr


def test_the_console_can_load_the_module_without_the_heavy_ones():
    code = ("import sys\nsys.path.insert(0, sys.argv[1])\nimport call_look\n"
            "print([m for m in ('search', 'flow', 'transcript', 'tracker', 'secretgate') if m in sys.modules])")
    got = subprocess.run([sys.executable, "-c", code, _PLUGIN], capture_output=True, text=True, timeout=30)
    assert got.stdout.strip() == "[]", got.stdout + got.stderr


def test_the_source_never_takes_the_writing_roads():
    with open(os.path.join(_PLUGIN, "call_look.py"), encoding="utf-8") as f:
        src = f.read()
    for bad in ("flow", "sessionlist", "tracker.connect(", "INSERT ", "UPDATE ", "DELETE "):
        assert bad not in src, bad


def test_no_text_goes_out_when_the_secret_rules_cannot_be_read(site, monkeypatch):
    monkeypatch.setattr(secretgate, "_rules", lambda: None)
    for name, args in (("issues", {"which": "working"}), ("issue", {"no": site.iid}), ("issue", {"no": site.iid, "part": "logs"}), ("queue", {})):
        assert call_look.call(str(site.folder), name, args) == (UNSEEN + "규칙", True), name


def test_group_titles_lose_only_the_secret_line(site):
    """한 줄로 이은 뒤에 거르면 제목째 빠진다 — 잇기 전에 걸러야 남은 말이 산다."""
    world = json.loads((site.folder / "world.json").read_text())
    world["groups"]["run"]["rows"][0].update(title=f"묶음 제목\ntoken={TOKEN}", fact=f"묶음 사실\ntoken={TOKEN}")
    (site.folder / "world.json").write_text(json.dumps(world, ensure_ascii=False))
    got, err = call_look.call(str(site.folder), "issues", {"which": "working"})
    assert not err and f"#{site.iid} 묶음 제목 | 5분 | 묶음 사실" in got and "ghp" not in got


def test_the_joined_answer_is_filtered_once_more(monkeypatch):
    monkeypatch.setitem(call_look._TOOLS, "queue", (lambda folder: ["남는 줄", f"token={TOKEN}"], "d", {}))
    assert call_look.call("x", "queue", {}) == ("남는 줄", False)


def test_a_decision_nobody_picked_says_so(site, server):
    conn = tracker.connect()
    try:
        did = tracker.add_decision(conn, site.iid, title="색 고르기", body="b", options=["파랑"])
        tracker.answer_decision(conn, did, answer="파랑", by=tracker.UNPICKED_BY[0])
        conn.commit()
    finally:
        conn.close()
    lines = server.tool("issue", no=site.iid, part="decisions")[0].split("\n")
    assert next(x for x in lines if "색 고르기" in x).endswith("→ 파랑 (사람이 고른 것이 아니라 저절로 정해짐)")
    assert next(x for x in lines if "날짜 고르기" in x).endswith("→ 내일로")


def test_a_limit_notice_is_not_an_answer(site, server):
    path = site.projects / "p" / f"{SID}.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()]
    rows.insert(2, {"type": "assistant", "uuid": "lim", "isApiErrorMessage": True, "timestamp": "2027-01-01T01:00:00Z",
                    "message": {"role": "assistant", "content": [{"type": "text", "text": "You've hit your limit"}]}})
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    for part in ("now", "talk"):
        got = server.tool("issue", no=site.iid, part=part)[0]
        assert "화면을 고쳤어요" in got and "your limit" not in got, part


def test_nothing_found_while_the_index_is_building_is_not_absent(monkeypatch):
    def half(words, **kw):
        search._note(search.INDEX_BUILDING_NOTICE)
        return {"이슈": []}

    monkeypatch.setattr(call_look, "_scrub_before_snippets", lambda: None)      # 이 프로세스의 색인 모듈을 바꾸지 않게
    monkeypatch.setattr(search, "search_all", half)
    assert call_look.call("x", "find", {"words": "화면"}) == (UNSEEN + "색인", True)
