"""bgtasks — 세션 기록에서 도는 백그라운드 작업을 읽는다(이슈 #20124). 행 꼴은 실제 기록(CLI 2.1.339, 2026-12-09)에서 확인했고
글은 지었다. 시각은 프로세스가 선 때(`START`)부터 센 초다."""
import builtins
import datetime
import json
import os
import threading

import pytest

import bgtasks
import transcript

SID = "11111111-2222-4333-8444-555555555555"
BASE = datetime.datetime(2026, 12, 8, 3, 0, 0, tzinfo=datetime.timezone.utc)
START = int(BASE.timestamp() * 1000)
OUT = f"/tmp/claude-1000/-srv-u-repo/{SID}/tasks/"


def ms(s):
    return START + int(round(s * 1000))


def ts(s):
    d = BASE + datetime.timedelta(seconds=s)
    return d.strftime("%Y-%m-%dT%H:%M:%S.") + f"{d.microsecond // 1000:03d}Z"


class Rec:
    """세션 하나의 기록 — `agent` 를 주면 그 하위 에이전트 기록에 쓴다. 파일 시각도 행의 시각에 맞춘다."""

    def __init__(self, root):
        self.root = root
        self.path = str(root / f"{SID}.jsonl")
        open(self.path, "w").close()
        self.n = 0
        self.out = OUT

    def jsonl(self, aid):
        return str(self.root / SID / "subagents" / f"agent-{aid}.jsonl")

    def row(self, row, s, agent=None):
        p = self.jsonl(agent) if agent else self.path
        os.makedirs(os.path.dirname(p), exist_ok=True)
        row = {"isSidechain": bool(agent), **({"agentId": agent} if agent else {}), **row, "timestamp": ts(s)}
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        os.utime(p, ns=(ms(s) * 10**6, ms(s) * 10**6))

    def use(self, name, tid, inp, s, agent=None):
        self.row({"type": "assistant", "message": {"id": "m" + tid, "role": "assistant", "stop_reason": "tool_use",
                  "content": [{"type": "tool_use", "id": tid, "name": name, "input": inp}]}}, s, agent)

    def result(self, tid, tr, s, agent=None, error=False, text="ok"):
        b = {"type": "tool_result", "tool_use_id": tid, "content": text, **({"is_error": True} if error else {})}
        self.row({"type": "user", "message": {"role": "user", "content": [b]}, "toolUseResult": tr}, s, agent)

    def say(self, text, s, agent=None, stop="end_turn"):
        self.row({"type": "assistant", "message": {"id": f"say{s}", "role": "assistant", "stop_reason": stop,
                  "content": [{"type": "text", "text": text}]}}, s, agent)

    def user(self, text, s, agent=None):
        self.row({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}, s, agent)

    def shell(self, tid, s, *, desc="시험을 돌린다", cmd="python3 -m pytest tests/test_a.py -q", agent=None, bg=True, took=0.1):
        inp = {"command": cmd, **({"description": desc} if desc else {}), **({"run_in_background": True} if bg else {})}
        self.use("Bash", "toolu_" + tid, inp, s, agent)
        self.result("toolu_" + tid, {"stdout": "", "stderr": "", "interrupted": False, "backgroundTaskId": tid,
                                     "backgroundOutputPath": self.out + tid + ".output"}, s + took, agent)

    def monitor(self, tid, s, *, desc="로그 지켜보기", agent=None, timeout=1800000):
        self.use("Monitor", "toolu_" + tid, {"description": desc, "command": "tail -f /srv/u/repo/app.log"}, s, agent)
        self.result("toolu_" + tid, {"taskId": tid, "timeoutMs": timeout, "persistent": False}, s + 0.1, agent)

    def note(self, tid, s, status="completed", summary="", *, use=True, tail="", op="enqueue"):
        x = f"<task-notification>\n<task-id>{tid}</task-id>\n"
        if use:
            x += f"<tool-use-id>toolu_{tid}</tool-use-id>\n"
        if status:
            x += f"<output-file>{OUT}{tid}.output</output-file>\n<status>{status}</status>\n"
        x += f"<summary>{summary}</summary>\n{tail}</task-notification>"
        self.row({"type": "queue-operation", "operation": op, "sessionId": SID, "content": x}, s)

    def stop(self, tid, s, agent=None):
        self.n += 1
        u = f"toolu_stop{self.n}"
        self.use("TaskStop", u, {"task_id": tid}, s, agent)
        self.result(u, {"message": f"Successfully stopped task: {tid}", "task_id": tid, "task_type": "local_bash", "command": "x"},
                    s + 0.05, agent)

    def meta(self, aid, **kw):
        p = self.jsonl(aid)[:-len(".jsonl")] + ".meta.json"
        os.makedirs(os.path.dirname(p), exist_ok=True)
        old = json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}
        new = {k: v for k, v in {**old, **kw}.items() if v is not None}
        with open(p, "w", encoding="utf-8") as f:
            json.dump(new, f, ensure_ascii=False)
        self.n += 1
        os.utime(p, ns=(START * 10**6 + self.n, START * 10**6 + self.n))      # 같은 tick 에 고쳐 써도 meta 기억이 갈린다

    def agent(self, aid, s, *, desc="리뷰", parent=None, fg=False, kind="general-purpose"):
        self.use("Agent", "toolu_" + aid, {"description": desc, "prompt": "고친 곳을 읽어라", "subagent_type": kind}, s, parent)
        self.meta(aid, agentType=kind, description=desc, toolUseId="toolu_" + aid, parentAgentId=parent,
                  requestShape="foreground" if fg else "background")
        if not fg:
            self.result("toolu_" + aid, {"isAsync": True, "status": "async_launched", "agentId": aid, "description": desc}, s + 0.1, parent)
        self.user("고친 곳을 읽어라", s + 0.2, aid)

    def waits(self, aid, s, *, use=False, desc="리뷰"):
        self.note(aid, s, "completed", f'Agent "{desc}" is waiting on its own background work', use=use,
                  tail="<note>It may resume on its own.</note>\n<result>기다린다</result>\n")

    def run(self):
        return bgtasks.running(self.path, START)

    def ids(self):
        return [i["id"] for i in self.run()["items"]]


@pytest.fixture
def rec(tmp_path, monkeypatch):
    monkeypatch.setattr(bgtasks, "_SESS", type(bgtasks._SESS)())
    monkeypatch.setattr(transcript, "_META_MEMO", {})                   # 매개변수만 다른 시험은 같은 폴더를 다시 받고 meta 시각도 같다
    return Rec(tmp_path)


# ── 명령과 지켜보기 ──

def test_shell_start_and_end(rec):
    rec.shell("b1", 10)
    r = rec.run()
    assert r["items"] == [{"id": "b1", "kind": "shell", "name": "시험을 돌린다", "mono": False, "brief": "python3 -m pytest test_a.py -q",
                           "t0": ms(10), "by": None, "byname": "", "type": "", "doing": "", "wait": None}]
    assert r["ends"] == {} and r["subs"] == []
    rec.note("b1", 60, "completed", 'Background command "시험을 돌린다" completed (exit code 0)')
    r = rec.run()
    assert r["items"] == [] and r["ends"] == {"b1": {"status": "completed", "code": 0, "at": ms(60)}}


def test_shell_without_description_is_named_from_command(rec):
    rec.shell("b1", 10, desc="", cmd="cd /srv/u/repo && bash /srv/u/repo/bin/bake.sh after > /srv/u/after.log 2>&1")
    it = rec.run()["items"][0]
    assert (it["name"], it["mono"], it["brief"]) == ("bash bake.sh after", True, "")


def test_names_are_cut_at_120(rec):
    rec.shell("b1", 10, desc="가" * 200, cmd="python3 run.py " + "x" * 300)
    it = rec.run()["items"][0]
    assert len(it["name"]) == 120 and len(it["brief"]) == 120


@pytest.mark.parametrize("summary, status, code", [
    ('Background command "exit code 3 을 본다" failed with exit code 144', "failed", 144),
    ('Background command "찾기" completed (exit code 1: No matches found)', "completed", 1),
    ('Background command "서버" completed (exit code -15)', "completed", -15),
    ('Background command "서버" was stopped because the system is running low on memory', "killed", None),
    ('Monitor "로그" script failed (exit 2)', "failed", 2)])
def test_failed_code(rec, summary, status, code):
    rec.shell("b1", 10)
    rec.note("b1", 60, status, summary)
    assert rec.run()["ends"]["b1"] == {"status": status, "code": code, "at": ms(60)}


def test_moved_to_background_bash(rec):
    rec.shell("b1", 10, bg=False, took=120)
    assert [(i["id"], i["kind"], i["t0"]) for i in rec.run()["items"]] == [("b1", "shell", ms(10))]


def test_plain_bash_is_not_a_task(rec):
    rec.use("Bash", "toolu_x", {"command": "ls"}, 10)
    rec.result("toolu_x", {"stdout": "a", "stderr": "", "interrupted": False}, 11)
    assert rec.ids() == []


def test_start_without_its_call_is_kept(rec):
    """짝 `tool_use` 를 못 찾으면 설명과 명령을 잃는 것이지 작업을 잃지 않는다."""
    rec.result("toolu_x", {"backgroundTaskId": "b1", "backgroundOutputPath": OUT + "b1.output"}, 10)
    assert [(i["id"], i["kind"], i["name"], i["t0"]) for i in rec.run()["items"]] == [("b1", "other", "", ms(10))]


def test_unknown_tool_is_other(rec):
    rec.use("Render", "toolu_x", {"run_in_background": True, "scene": "a"}, 10)
    rec.result("toolu_x", {"backgroundTaskId": "r1"}, 11)
    assert [(i["id"], i["kind"], i["name"], i["mono"]) for i in rec.run()["items"]] == [("r1", "other", "Render", False)]


def test_monitor_event_is_not_end(rec):
    rec.monitor("m1", 10)
    rec.note("m1", 20, None, 'Monitor event: "로그 지켜보기"', use=False, tail="<event>한 줄</event>\n")
    rec.note("m1", 21, None, 'Monitor event: "로그 지켜보기"', use=False, tail="<event><status>failed</status></event>\n")
    assert [(i["id"], i["kind"], i["name"], i["brief"]) for i in rec.run()["items"]] == [
        ("m1", "monitor", "로그 지켜보기", "tail -f app.log")]
    rec.note("m1", 30, "completed", 'Monitor "로그 지켜보기" stream ended', tail="<event>끝 줄</event>\n")
    r = rec.run()
    assert r["items"] == [] and r["ends"]["m1"] == {"status": "completed", "code": None, "at": ms(30)}


def test_monitor_expiry_is_end(rec):
    """시한이 찬 모니터는 `<status>` 없이 이 글만 남긴다(실제 기록의 모니터 640건 가운데 101건)."""
    rec.monitor("m1", 10, timeout=600000)
    rec.note("m1", 609.9, None, 'Monitor event: "로그 지켜보기"', use=False,
             tail="<event>[Monitor expired after 10m with no events delivered. Re-arm it if you still need the watch.]</event>\n")
    r = rec.run()
    assert r["items"] == [] and r["ends"]["m1"] == {"status": "stopped", "code": None, "at": ms(609.9)}


def test_failed_monitor_call_is_not_a_task(rec):
    rec.use("Monitor", "toolu_x", {"description": "d", "command": "c"}, 10)
    rec.result("toolu_x", "Error: blocked", 11, error=True)
    assert rec.ids() == []


def test_todo_taskid_is_not_monitor(rec):
    rec.monitor("m1", 5)
    rec.use("TaskUpdate", "toolu_t", {"taskId": "3", "status": "completed"}, 10)
    rec.result("toolu_t", {"success": True, "taskId": "3", "updatedFields": ["status"]}, 11, text='"Monitor" 를 고쳤다')
    assert rec.ids() == ["m1"]


def test_quoted_notification(rec):
    rec.shell("b1", 10)
    x = "<task-notification>\n<task-id>b1</task-id>\n<status>completed</status>\n<summary>s</summary>\n</task-notification>"
    rec.user(x, 20)
    rec.say(x, 21)
    rec.row({"type": "queue-operation", "operation": "enqueue", "content": "이 글이 뭐야?\n" + x}, 22)
    rec.row({"type": "api-request-blob", "content": x, "operation": "enqueue"}, 23)
    rec.note("b1", 24, "completed", "s", op="remove")
    assert rec.ids() == ["b1"]


def test_taskstop_ends(rec):
    rec.shell("b1", 10)
    rec.shell("b2", 11)
    rec.stop("b1", 20)
    r = rec.run()
    assert [i["id"] for i in r["items"]] == ["b2"]
    assert r["ends"] == {"b1": {"status": "stopped", "code": None, "at": ms(20.05)}}


def test_failed_taskstop_is_not_end(rec):
    rec.shell("b1", 10)
    rec.use("TaskStop", "toolu_s", {"task_id": "b1"}, 20)
    rec.result("toolu_s", "Error: Task b1 is not running", 21, error=True)
    assert rec.ids() == ["b1"]


def test_killed(rec):
    rec.shell("b1", 10)
    rec.note("b1", 20, "killed", 'Background command "시험을 돌린다" was stopped')
    r = rec.run()
    assert r["items"] == [] and r["ends"]["b1"]["status"] == "killed"


def test_one_note_for_many_tasks(rec):
    rec.shell("b1", 10)
    rec.shell("b2", 11)
    rec.row({"type": "queue-operation", "operation": "enqueue", "content":
             "<task-notification>\n<task-id>b1</task-id>\n<task-id>b2</task-id>\n<status>stopped</status>\n"
             "<summary>2 background shell command tasks didn't finish</summary>\n</task-notification>"}, 20)
    assert rec.ids() == []


def test_ends_keep_the_latest_20(rec):
    for k in range(25):
        rec.shell(f"b{k}", 10 + k)
        rec.note(f"b{k}", 100 + k, "completed", "x completed (exit code 0)")
    assert sorted(rec.run()["ends"]) == sorted(f"b{k}" for k in range(5, 25))


def test_before_process_start_is_gone(rec):
    rec.shell("old", -50)
    rec.agent("a0", -40)
    rec.shell("oldsub", -30, agent="a0")
    rec.shell("gone", -20)
    rec.note("gone", 5, "stopped", "Background shell command didn't finish before the previous session ended")
    rec.shell("new", 10)
    r = rec.run()
    assert [i["id"] for i in r["items"]] == ["new"] and r["ends"] == {} and r["subs"] == []
    assert bgtasks.find(rec.path, START, "old") is None and bgtasks.find(rec.path, START, "a0") is None


def test_unknown_start_is_none(rec):
    rec.shell("b1", 10)
    for p, s in ((rec.path, 0), (rec.path, None), (None, START)):
        assert bgtasks.running(p, s) is None and bgtasks.find(p, s, "b1") is None


def test_missing_file_is_empty(tmp_path):
    assert bgtasks.running(str(tmp_path / "none.jsonl"), START) == {"items": [], "ends": {}, "subs": []}


# ── 하위 에이전트 ──

def test_agent_running(rec):
    rec.agent("a1", 10, desc="작업 1 구현", kind="code-reviewer")
    rec.use("Bash", "toolu_t", {"command": "python3 -m pytest -q\necho"}, 12, "a1")
    r = rec.run()
    assert r["items"] == [{"id": "a1", "kind": "agent", "name": "작업 1 구현", "mono": False, "brief": "", "t0": ms(10), "by": None,
                           "byname": "", "type": "code-reviewer", "doing": "Bash python3 -m pytest -q", "wait": None}]
    assert r["subs"] == transcript.subagents(rec.path)                  # `transcript.signal` 에 그대로 들어가는 꼴
    rec.result("toolu_t", {"stdout": ""}, 13, "a1")
    assert rec.run()["items"][0]["doing"] == ""
    rec.say("다 했다", 14, "a1")
    rec.meta("a1", finished=True)
    rec.note("a1", 15, "completed", 'Agent "작업 1 구현" finished', tail="<result><status>failed</status></result>\n")
    r = rec.run()
    assert r["items"] == [] and r["subs"] == [] and r["ends"]["a1"] == {"status": "completed", "code": None, "at": ms(15)}


def test_agent_doing_is_cut_at_160(rec):
    rec.agent("a1", 10)
    rec.use("Bash", "toolu_t", {"command": "x" * 400}, 12, "a1")
    assert len(rec.run()["items"][0]["doing"]) == 160


def test_agent_without_record_yet(rec):
    rec.agent("a1", 10)
    os.unlink(rec.jsonl("a1"))
    r = rec.run()
    assert [(i["id"], i["t0"], i["doing"]) for i in r["items"]] == [("a1", ms(10), "")] and r["subs"][0]["tools"] == []


def test_agent_start_falls_back_to_its_first_row(rec):
    rec.meta("a1", agentType="code-review", description="", toolUseId="toolu_skill")       # Skill 이 띄운 것은 Agent 호출이 없다
    rec.user("맡긴 글", 12, "a1")
    rec.say("읽는다", 14, "a1", stop="tool_use")
    assert [(i["id"], i["name"], i["t0"]) for i in rec.run()["items"]] == [("a1", "code-review", ms(12))]


def test_agent_shell_owner(rec):
    rec.agent("a1", 10, desc="작업 1 구현")
    rec.shell("b1", 20, agent="a1")
    it = {i["id"]: i for i in rec.run()["items"]}
    assert (it["b1"]["by"], it["b1"]["byname"]) == ("a1", "작업 1 구현") and it["a1"]["by"] is None
    rec.stop("a1", 30)
    it = {i["id"]: i for i in rec.run()["items"]}
    assert list(it) == ["b1"] and (it["b1"]["by"], it["b1"]["byname"]) == ("a1", "작업 1 구현")
    rec.note("b1", 40, "completed", "x completed (exit code 0)")        # 하위 셸의 끝도 본 기록에 온다
    assert rec.ids() == []


def test_agent_shell_stopped_in_its_own_record(rec):
    rec.agent("a1", 10)
    rec.shell("b1", 20, agent="a1")
    rec.stop("b1", 30, agent="a1")
    assert rec.ids() == ["a1"]


def test_agent_waiting_on_its_shell(rec):
    rec.agent("a1", 10)
    rec.shell("b1", 20, agent="a1")
    assert {i["id"]: i["wait"] for i in rec.run()["items"]} == {"a1": None, "b1": None}      # 턴이 안 끝났으면 생각하는 중
    assert bgtasks.wait_stamp(rec.path) == ()
    rec.say("명령이 끝나면 잇는다", 25, "a1")
    rec.meta("a1", finished=True)
    rec.waits("a1", 25.1)
    r = rec.run()
    assert {i["id"]: i["wait"] for i in r["items"]} == {"a1": ms(25), "b1": None}
    assert [s["id"] for s in r["subs"]] == ["a1"] and "a1" not in r["ends"]
    st = os.stat(rec.jsonl("a1"))
    assert bgtasks.wait_stamp(rec.path) == (("a1", st.st_mtime_ns, st.st_size),)
    rec.note("b1", 40, "completed", "x completed (exit code 0)")
    assert [(i["id"], i["wait"]) for i in rec.run()["items"]] == [("a1", None)]              # 세션이 깨우는 중
    rec.user("<task-notification>…", 41, "a1")
    assert bgtasks.wait_stamp(rec.path) != (("a1", st.st_mtime_ns, st.st_size),)
    rec.say("다 했다", 50, "a1")
    rec.note("a1", 50.1, "completed", 'Agent "리뷰" finished', use=False)
    r = rec.run()
    assert r["items"] == [] and r["ends"]["a1"]["status"] == "completed" and bgtasks.wait_stamp(rec.path) == ()


@pytest.mark.parametrize("how", ["expired", "killed"])
def test_waiting_agent_nobody_wakes(rec, how):
    """마지막 작업이 시한이 차거나 중단돼 끝나면 하위 에이전트를 아무도 안 깨운다 — 목록에 남기지 않고, 다시 이어 띄우면 싣는다."""
    rec.agent("a1", 10)
    rec.monitor("m1", 20, agent="a1")
    rec.say("기다린다", 25, "a1")
    rec.meta("a1", finished=True)
    rec.waits("a1", 25.1)
    assert {i["id"]: i["wait"] for i in rec.run()["items"]} == {"a1": ms(25), "m1": None}
    if how == "expired":
        rec.note("m1", 90, None, "Monitor event", use=False, tail="<event>[Monitor expired after 1m with no events delivered.]</event>\n")
    else:
        rec.note("m1", 90, "killed", 'Monitor "로그 지켜보기" stopped')
    r = rec.run()
    assert r["items"] == [] and r["subs"] == [] and r["ends"]["a1"] == {"status": "completed", "code": None, "at": ms(90)}
    rec.user("이어서 해", 100, "a1")
    r = rec.run()
    assert [i["id"] for i in r["items"]] == ["a1"] and [s["id"] for s in r["subs"]] == ["a1"] and "a1" not in r["ends"]


def test_agent_with_open_tool_is_not_waiting(rec):
    rec.agent("a1", 10)
    rec.shell("b1", 20, agent="a1")
    rec.say("기다린다", 25, "a1")
    rec.waits("a1", 25.1)
    rec.user("글이 왔다", 30, "a1")
    rec.use("Read", "toolu_r", {"file_path": "/srv/u/a.py"}, 31, "a1")
    it = {i["id"]: i for i in rec.run()["items"]}
    assert (it["a1"]["wait"], it["a1"]["doing"]) == (None, "Read /srv/u/a.py")


def test_agent_stopped_without_finished(rec):
    rec.agent("a1", 10)
    rec.user("[Request interrupted by user]", 19.99, "a1")
    rec.note("a1", 20, "killed", 'Agent "리뷰" was stopped by Claude')
    rec.stop("a1", 20)
    rec.agent("a2", 30)
    rec.meta("a2", stoppedByUser=True)
    r = rec.run()
    assert r["items"] == [] and r["subs"] == []
    assert r["ends"]["a1"]["status"] == "stopped" and r["ends"]["a2"]["status"] == "stopped"


def test_agent_interrupted_leaves_only_its_last_row(rec):
    """Esc 로 끊긴 하위 에이전트는 끝 알림도 `finished` 도 없다(실제 기록 7건) — 마지막 행이 끊겼다는 글이면 끝이다. 뒤에 행이 이어지면 산다."""
    rec.agent("a1", 10)
    rec.use("Bash", "toolu_t", {"command": "sleep 9"}, 12, "a1")
    rec.result("toolu_t", "User rejected tool use", 13, "a1", error=True)
    rec.user("[Request interrupted by user for tool use]", 13.01, "a1")
    r = rec.run()
    assert r["items"] == [] and r["ends"]["a1"] == {"status": "stopped", "code": None, "at": ms(13.01)}
    rec.user("이어서 해", 20, "a1")
    assert rec.ids() == ["a1"]


def test_agent_resumed(rec):
    rec.agent("a1", 10)
    rec.say("다 했다", 20, "a1")
    rec.meta("a1", finished=True)
    rec.note("a1", 20.1, "completed", 'Agent "리뷰" finished')
    assert rec.ids() == []
    rec.meta("a1", finished=None)
    assert rec.ids() == []                                              # 끝보다 늦은 행이 아직 없다
    rec.user("한 가지 더", 30, "a1")
    r = rec.run()
    assert [(i["id"], i["t0"]) for i in r["items"]] == [("a1", ms(10))] and "a1" not in r["ends"]
    rec.say("했다", 40, "a1")
    rec.meta("a1", finished=True)
    rec.note("a1", 40.1, "failed", 'Agent "리뷰" failed: API Error', use=False)
    r = rec.run()
    assert r["items"] == [] and r["ends"]["a1"] == {"status": "failed", "code": None, "at": ms(40.1)}


@pytest.mark.parametrize("how", ["interrupted", "stoppedByUser"])
def test_agent_resumed_then_stopped_is_not_its_old_end(rec, how):
    """다시 이어 띄운 뒤에 멈췄으면 앞 회의 끝 알림(`completed`)이 아니라 멈춘 것이 끝이다."""
    rec.agent("a1", 10)
    rec.say("다 했다", 20, "a1")
    rec.note("a1", 20.1, "completed", 'Agent "리뷰" finished')
    rec.user("한 가지 더", 30, "a1")
    assert rec.ids() == ["a1"]
    if how == "interrupted":
        rec.user("[Request interrupted by user]", 35, "a1")
    else:
        rec.say("읽는다", 35, "a1", stop="tool_use")
        rec.meta("a1", stoppedByUser=True)
    end = {"status": "stopped", "code": None, "at": ms(35)}
    r = rec.run()
    assert r["items"] == [] and r["subs"] == [] and r["ends"]["a1"] == end
    rec.note("a1", 35.2, "killed", 'Agent "리뷰" was stopped', use=False)                    # 멈춘 뒤에 온 알림은 그대로 쓴다
    assert rec.run()["ends"]["a1"] == {"status": "killed", "code": None, "at": ms(35.2)}


def test_foreground_agent(rec):
    rec.agent("a1", 10, fg=True)
    rec.use("Grep", "toolu_g", {"pattern": "x"}, 12, "a1")
    assert [(i["id"], i["doing"]) for i in rec.run()["items"]] == [("a1", "Grep x")]
    rec.say("찾았다", 20, "a1")
    rec.result("toolu_a1", {"status": "completed", "agentId": "a1", "agentType": "general-purpose", "content": []}, 20.1)
    r = rec.run()                                                       # meta 의 finished 를 기다리지 않는다
    assert r["items"] == [] and r["ends"]["a1"] == {"status": "completed", "code": None, "at": ms(20.1)}


def test_foreground_agent_interrupted(rec):
    """부모의 `Agent` 결과가 글이나 오류로 닫혀도 끝이다 — 앞에서 부른 것을 Esc 로 끊은 실제 기록은 못 찾았다(다른 도구의 꼴)."""
    rec.agent("a1", 10, fg=True)
    rec.use("Grep", "toolu_g", {"pattern": "x"}, 12, "a1")
    rec.result("toolu_a1", "User rejected tool use", 15, error=True)
    rec.user("[Request interrupted by user for tool use]", 15.01)
    r = rec.run()
    assert r["items"] == [] and r["ends"]["a1"]["status"] == "stopped"


def test_nested_agent(rec):
    rec.agent("a1", 10, desc="겉")
    rec.agent("a2", 20, desc="속", parent="a1")
    rec.say("속을 기다린다", 25, "a1")
    rec.meta("a1", finished=True)
    rec.waits("a1", 25.1)
    it = {i["id"]: i for i in rec.run()["items"]}
    assert (it["a2"]["by"], it["a2"]["byname"], it["a2"]["t0"]) == ("a1", "겉", ms(20)) and it["a1"]["wait"] == ms(25)
    rec.note("a2", 30, "completed", 'Agent "속" finished')
    rec.meta("a2", finished=True)
    assert rec.ids() == ["a1"]


@pytest.mark.parametrize("ids", [("a1", "a2", "a3"), ("a3", "a2", "a1")])
def test_nested_waiting_agents_nobody_wakes(rec, ids):
    """가장 속의 것을 아무도 안 깨우면 그것을 기다리는 겉의 것들도 안 깨어난다 — 번호 순서와 무관하다."""
    for k, aid in enumerate(ids):
        rec.agent(aid, 10 + k, parent=ids[k - 1] if k else None)
    rec.monitor("m1", 20, agent=ids[2])
    for k, aid in enumerate(reversed(ids)):
        rec.say("기다린다", 25 + k, aid)
        rec.meta(aid, finished=True)
        rec.waits(aid, 25.1 + k)
    assert sorted(rec.ids()) == ["a1", "a2", "a3", "m1"]
    rec.note("m1", 90, None, "Monitor event", use=False, tail="<event>[Monitor expired after 1m with no events delivered.]</event>\n")
    r = rec.run()
    assert r["items"] == [] and r["subs"] == []
    assert [r["ends"][a] for a in ids] == [{"status": "completed", "code": None, "at": ms(90)}] * 3
    rec.user("이어서 해", 100, ids[2])                                  # 속의 것을 다시 띄우면 겉의 것도 다시 기다린다
    assert sorted(rec.ids()) == ["a1", "a2", "a3"]


def test_agent_parents_in_a_circle_or_missing(rec):
    for aid, parent in (("a1", "a2"), ("a2", "a1"), ("a3", "a3"), ("a4", "none")):
        rec.agent(aid, 10)
        rec.meta(aid, parentAgentId=parent, finished=True)
        rec.say("기다린다", 25, aid)
        rec.waits(aid, 25.1)
    assert sorted(rec.ids()) == ["a1", "a2", "a3", "a4"]


def test_finished_agent_before_its_notice(rec):
    """meta 의 `finished` 가 끝 알림보다 먼저 선다 — 목록에서 빠졌으면 `find` 도 끝났다고 한다."""
    rec.agent("a1", 10)
    rec.say("다 했다", 20, "a1")
    rec.meta("a1", finished=True)
    end = {"status": "completed", "code": None, "at": ms(20)}
    r = rec.run()
    assert r["items"] == [] and r["ends"] == {"a1": end} and bgtasks.find(rec.path, START, "a1")["end"] == end


@pytest.mark.parametrize("resumed", [False, True])
def test_waiting_agent_before_its_notice(rec, resumed):
    """자기 명령을 기다리며 턴을 닫은 것은 기다린다는 알림이 오기 전에도 산 것이다. 끝 알림이 왔으면 그 명령이 돌아도 끝이다."""
    rec.agent("a1", 10)
    if resumed:
        rec.say("다 했다", 12, "a1")
        rec.note("a1", 12.1, "completed", 'Agent "리뷰" finished')
        rec.user("한 가지 더", 15, "a1")
    rec.shell("b1", 20, agent="a1")
    rec.say("명령이 끝나면 잇는다", 25, "a1")
    rec.meta("a1", finished=True)
    r = rec.run()
    assert {i["id"]: i["wait"] for i in r["items"]} == {"a1": ms(25), "b1": None}
    assert [s["id"] for s in r["subs"]] == ["a1"] and r["ends"] == {} and bgtasks.find(rec.path, START, "a1")["end"] is None
    rec.note("a1", 25.1, "completed", 'Agent "리뷰" finished', use=False)
    r = rec.run()
    assert [i["id"] for i in r["items"]] == ["b1"] and r["ends"]["a1"]["at"] == ms(25.1) and r["subs"] == []


def test_fork_record_copies_its_parent(rec):
    """갈라 띄운 하위 에이전트의 기록은 부모의 행을 베껴 시작하고, 제 호출의 결과(「that fork is you」)까지 든다 — 부모의 명령을 제 것으로,
    제 시작을 제 끝으로 읽으면 안 된다."""
    rec.agent("z1", 10, desc="부모")
    rec.shell("b1", 15, agent="z1")
    rec.agent("a1", 20, desc="갈래", parent="z1", kind="fork")
    rec.meta("a1", isFork=True)
    os.unlink(rec.jsonl("a1"))
    rec.shell("b1", 15, agent="a1")
    rec.use("Agent", "toolu_a1", {"description": "갈래", "prompt": "나눠 맡아라"}, 20, "a1")
    rec.result("toolu_a1", None, 20.1, "a1", text="Fork started — that fork is you.")
    rec.say("한다", 21, "a1", stop="tool_use")
    it = {i["id"]: i for i in rec.run()["items"]}
    assert sorted(it) == ["a1", "b1", "z1"] and it["b1"]["by"] == "z1" and it["a1"]["t0"] == ms(20)


# ── find ──

def test_find(rec):
    cmd = "bash /srv/u/repo/bake.sh > /srv/u/after.log\necho 끝"
    rec.shell("b1", 10, cmd=cmd)
    rec.agent("a1", 20)
    rec.note("b1", 30, "failed", "x failed with exit code 2")
    b = bgtasks.find(rec.path, START, "b1")
    assert (b["kind"], b["name"], b["cmd"], b["out"], b["prompt_id"], b["jsonl"]) == (
        "shell", "시험을 돌린다", cmd, OUT + "b1.output", "", "")
    assert b["end"] == {"status": "failed", "code": 2, "at": ms(30)}
    a = bgtasks.find(rec.path, START, "a1")
    assert (a["kind"], a["cmd"], a["out"], a["prompt_id"], a["jsonl"], a["end"]) == ("agent", "", "", "toolu_a1", rec.jsonl("a1"), None)
    assert bgtasks.find(rec.path, START, "zz") is None


# ── 상세 ──

@pytest.fixture
def box(rec, tmp_path, monkeypatch):
    """Claude 임시 폴더를 `tmp_path` 로 돌린다 → 이 세션의 작업 폴더. 폴더 이름은 기록 폴더와 다르다(워크트리로 옮긴 세션)."""
    root = tmp_path / "claude-tmp"
    d = root / "-srv-u-other" / SID / "tasks"
    d.mkdir(parents=True)
    (root / "-srv-u-first").mkdir()
    monkeypatch.setattr(bgtasks, "TMP_ROOT", str(root))
    monkeypatch.setattr(bgtasks, "_PROMPTS", {})
    rec.out = str(d) + "/"
    return d


def look(rec, tid):
    return bgtasks.detail(bgtasks.find(rec.path, START, tid), {})


def test_output_cleanup(rec, box):
    rec.shell("b1", 10, cmd="bash bake.sh > /srv/u/after.log 2>&1")
    f = box / "b1.output"
    f.write_bytes(b"\x1b[31mred\x1b[0m\n10%\r50%\r100%\n<b>&\n")
    os.utime(f, ns=(ms(20) * 10**6, ms(20) * 10**6))
    d = look(rec, "b1")
    assert d["out"] == {"text": "red\n100%\n<b>&", "cut": False, "mt": ms(20)} and d["miss"] is False
    assert (d["id"], d["kind"], d["cmd"], d["to"], d["agent"], d["end"]) == (
        "b1", "shell", "bash bake.sh > /srv/u/after.log 2>&1", "after.log", None, None)
    f.write_bytes("한글 줄을 길게 쓴다 0123456789\n".encode() * 3000)
    d = look(rec, "b1")["out"]
    lines = d["text"].split("\n")
    assert d["cut"] is True and "�" not in d["text"] and len(lines) == 200 and set(lines) == {"한글 줄을 길게 쓴다 0123456789"}


@pytest.mark.parametrize("raw, text", [
    (b"\x1b]0;title\x07a\x1b]8;;http://x\x1b\\b\x1b]8;;\x1b\\\n", "ab"),         # OSC — 창 제목과 링크
    (b"\x1b(B\x1b[m\x1b[?25lx\x1b[2K\n", "x"),                                  # 글자 집합 고르기, 커서 숨기기
    (b"a\r\nb\r\n", "a\nb"),                                                    # 줄 끝의 CR 은 줄을 안 지운다
    (b"30%\r60%\r", "60%"),                                                     # 다음 값을 아직 안 쓴 진행 줄
    (b"a\tb\x00\x07\x08c\x7f\xc2\x9b\n", "a\tbc"),
    ("끝이 잘린 한".encode() + "글".encode()[:2], "끝이 잘린 한"),              # 아직 덜 쓴 글자
    (b"ok \xff\n", "ok �"),
    (b"\n\nx\n\n", "\n\nx\n"),
    (b"", ""),
])
def test_output_text(rec, box, raw, text):
    rec.shell("b1", 10)
    (box / "b1.output").write_bytes(raw)
    d = look(rec, "b1")
    assert d["out"]["text"] == text and d["out"]["cut"] is False and d["miss"] is False


def test_output_one_long_line(rec, box):
    """개행이 하나뿐인 긴 줄은 버리면 남는 것이 없다 — 그 끝을 준다. 앞이 글자 가운데서 잘려도 대체 글자가 안 남는다."""
    rec.shell("b1", 10)
    for pad in range(3):
        for tail in (b"", b"\n"):
            (box / "b1.output").write_bytes(b"x" * pad + "가".encode() * 9000 + tail)
            o = look(rec, "b1")["out"]
            assert set(o["text"]) == {"가"} and 16384 - 6 <= len(o["text"].encode()) <= 16384 and o["cut"] is True


def test_output_keeps_a_whole_first_line(rec, box):
    """16KB 의 앞 끝이 줄의 첫머리면 그 줄은 안 잘렸다. 줄 수가 먼저 차면 그것도 자른 것이다."""
    rec.shell("b1", 10)
    (box / "b1.output").write_bytes(b"old\n" + b"first" + b"y" * (16384 - 8) + b"\nz\n")
    o = look(rec, "b1")["out"]
    assert o["text"].startswith("firsty") and o["text"].endswith("y\nz") and o["cut"] is True
    (box / "b1.output").write_bytes(b"".join(b"%d\n" % i for i in range(201)))
    o = look(rec, "b1")["out"]
    assert o["text"].split("\n")[0] == "1" and o["cut"] is True


def test_output_missing(rec, box):
    rec.shell("b1", 10)
    d = look(rec, "b1")
    assert d["out"] is None and d["miss"] is True and d["cmd"]
    (box / "b1.output").write_bytes(b"")
    e = look(rec, "b1")
    assert e["out"]["text"] == "" and e["miss"] is False and e["v"] != d["v"]


def test_output_symlink_outside(rec, box, tmp_path):
    """작업 폴더의 이름이 다른 파일로 이어지면 안 연다 — 파일이 링크여도, 폴더가 링크여도."""
    (tmp_path / "secret").write_text("비밀")
    rec.shell("b1", 10)
    (box / "b1.output").symlink_to(tmp_path / "secret")
    rec.shell("b2", 11)
    (box / "b3.output").write_text("다른 작업의 출력")
    (box / "b2.output").symlink_to(box / "b3.output")
    away, sess = tmp_path / "away", tmp_path / "claude-tmp" / "-srv-u-first" / SID
    away.mkdir()
    sess.mkdir()
    (away / "b4.output").write_text("비밀")
    (sess / "tasks").symlink_to(away)
    rec.out = str(sess / "tasks") + "/"
    rec.shell("b4", 12)
    for tid in ("b1", "b2", "b4"):
        d = look(rec, tid)
        assert d["out"] is None and d["miss"] is True, tid


@pytest.mark.parametrize("what", ["file", "folder"])
def test_output_swapped_after_the_check(rec, box, tmp_path, monkeypatch, what):
    """자리를 본 뒤 여는 사이에 파일이나 폴더를 링크로 바꿔도 안 따라간다."""
    away, f, real = tmp_path / "away", box / "b1.output", os.path.realpath
    away.mkdir()
    (away / "b1.output").write_text("비밀")
    f.write_text("내 출력")
    rec.shell("b1", 10)
    swapped = []

    def swap(p, **kw):
        out = real(p, **kw)
        if str(p) == str(f) and not swapped:
            swapped.append(out)
            if what == "file":
                f.unlink()
                f.symlink_to(away / "b1.output")
            else:
                box.rename(tmp_path / "moved")
                box.symlink_to(away)
        return out
    assert look(rec, "b1")["out"]["text"] == "내 출력"
    monkeypatch.setattr(os.path, "realpath", swap)
    d = look(rec, "b1")
    assert swapped and f.read_text() == "비밀" and d["out"] is None and d["miss"] is True


def test_output_must_be_a_plain_file(rec, box):
    """쓰는 쪽 없는 관(FIFO)을 그냥 열면 요청이 선다."""
    rec.shell("b1", 10)
    os.mkfifo(box / "b1.output")
    rec.shell("b2", 11)
    (box / "b2.output").mkdir()
    assert look(rec, "b1")["miss"] is True and look(rec, "b2")["miss"] is True


def test_output_other_session_dir(rec, box, tmp_path):
    """기록에 적힌 자리라도 이 세션의 작업 폴더가 아니거나 이름이 번호와 다르면 안 연다."""
    root = tmp_path / "claude-tmp"
    other = root / "-srv-u-other" / "99999999-2222-4333-8444-555555555555" / "tasks"
    deep = root / "-srv-u-other" / "deep" / SID / "tasks"
    for d in (other, deep):
        d.mkdir(parents=True)
        (d / "b1.output").write_text("남의 출력")
    (box / "x.output").write_text("다른 작업")
    (tmp_path / "b1.output").write_text("밖")
    rec.shell("b1", 10)
    task = bgtasks.find(rec.path, START, "b1")
    for out in (other / "b1.output", deep / "b1.output", box / "x.output", tmp_path / "b1.output", "b1.output", "a\0b", str(root)):
        d = bgtasks.detail(dict(task, out=str(out)), {})
        assert d["out"] is None and d["miss"] is True, out


def test_monitor_output_by_session_id(rec, box, monkeypatch, tmp_path):
    """지켜보기는 기록에 출력 자리가 없다 — 세션 번호로 찾는다. 파일은 첫 줄을 쓸 때 생겨서, 이 세션의 임시 폴더가 있으면 없는 파일은
    빈 출력이고 폴더도 없으면 다른 컴퓨터다(2026-12-09 산 세션에서 봤다). 명령은 띄울 때 파일이 생기므로 없으면 없는 것이다."""
    rec.monitor("m1", 10)
    rec.shell("b1", 11)
    d = look(rec, "m1")
    assert d["out"] == {"text": "", "cut": False, "mt": ms(10)} and d["miss"] is False
    assert look(rec, "b1")["miss"] is True
    with monkeypatch.context() as m:
        m.setattr(bgtasks, "TMP_ROOT", str(tmp_path / "none"))
        assert look(rec, "m1")["miss"] is True
    (box / "m1.output").write_text("line 1\nline 2\n")
    d = look(rec, "m1")
    assert d["kind"] == "monitor" and d["out"]["text"] == "line 1\nline 2" and d["cmd"] == "tail -f /srv/u/repo/app.log"


def test_detail_version_and_end(rec, box):
    rec.shell("b1", 10)
    f = box / "b1.output"
    f.write_text("a\n")
    a = look(rec, "b1")
    assert look(rec, "b1")["v"] == a["v"] and a["now"] > ms(0)
    with open(f, "a") as h:
        h.write("b\n")
    b = look(rec, "b1")
    rec.note("b1", 60, "failed", "x failed with exit code 144")
    c = look(rec, "b1")
    assert len({a["v"], b["v"], c["v"]}) == 3 and b["end"] is None and c["end"] == {"status": "failed", "code": 144, "at": ms(60)}
    t = dict(bgtasks.find(rec.path, START, "b1"), end=None)
    assert bgtasks.detail(t, {"b1": {"status": "killed", "code": None, "at": 1}})["end"]["status"] == "killed"


def test_agent_detail(rec, box):
    rec.agent("a1", 10)
    d = look(rec, "a1")
    assert d["agent"] == {"mt": ms(10.2), "doing": "", "wait": None, "say": "", "recent": [], "prompt": "고친 곳을 읽어라"}
    assert d["out"] is None and d["miss"] is False and d["kind"] == "agent"
    rec.say("먼저 읽는다", 11, "a1", stop="tool_use")
    for i in range(6):
        rec.use("Bash", f"toolu_t{i}", {"command": f"echo {i}\necho 둘째"}, 12 + i, "a1")
        if i < 5:
            rec.result(f"toolu_t{i}", {"stdout": ""}, 12.5 + i, "a1")
    e = look(rec, "a1")
    assert e["v"] != d["v"] and e["agent"]["say"] == "먼저 읽는다" and e["agent"]["doing"] == "Bash echo 5" and e["agent"]["mt"] == ms(17)
    assert e["agent"]["recent"] == [["Bash", f"echo {i}", ms(12 + i)] for i in (5, 4, 3, 2, 1)]


def test_agent_detail_moves_when_only_its_wait_ends(rec, box):
    """자기 명령이 끝나면 하위 에이전트의 기록은 그대로여도 「기다리는 중」이 풀린다 — 판 표시도 바뀐다."""
    rec.agent("a1", 10)
    rec.shell("b1", 11, agent="a1")
    rec.say("기다린다", 12, "a1")
    rec.meta("a1", finished=True)
    rec.waits("a1", 12.1)
    a = look(rec, "a1")
    rec.note("b1", 30, "completed", "x completed (exit code 0)")
    b = look(rec, "a1")
    assert (a["agent"]["wait"], b["agent"]["wait"]) == (ms(12), None) and a["v"] != b["v"]


def test_agent_detail_row_between_find_and_stat(rec, box):
    """표를 읽은 뒤 상세가 파일을 재기 전에 행이 붙으면 새 크기에 옛 「지금 하는 일」이 실린다 — 다음 물음이 같은 판이면 안 고쳐진다."""
    rec.agent("a1", 10)
    rec.use("Bash", "toolu_t", {"command": "echo 1"}, 11, "a1")
    old = bgtasks.find(rec.path, START, "a1")
    rec.result("toolu_t", {"stdout": ""}, 12, "a1")
    rec.use("Read", "toolu_u", {"file_path": "/srv/u/가.py"}, 12, "a1")
    a, b = bgtasks.detail(old), look(rec, "a1")
    assert b["agent"]["doing"] == "Read /srv/u/가.py" and (a["agent"]["doing"] == b["agent"]["doing"] or a["v"] != b["v"])
    assert look(rec, "a1")["v"] == b["v"] and b["v"].isascii()


def test_agent_detail_never_opens_its_output(rec, box):
    """하위 에이전트의 `.output` 은 그 기록으로 가는 링크다 — 열지 않는다."""
    rec.agent("a1", 10)
    (box / "a1.output").write_text("안 읽는 글")
    assert "안 읽는 글" not in json.dumps(look(rec, "a1"), ensure_ascii=False)


def test_agent_without_record_detail(rec, box):
    """막 뜬 하위 에이전트는 기록이 아직 없다 — 못 읽은 것이 아니다."""
    rec.use("Agent", "toolu_a1", {"description": "x", "prompt": "맡긴 글"}, 10)
    rec.meta("a1", description="x", agentType="t", toolUseId="toolu_a1")
    d = look(rec, "a1")
    assert d["agent"] == {"mt": ms(10), "doing": "", "wait": None, "say": "", "recent": [], "prompt": "맡긴 글"} and d["miss"] is False


def test_agent_prompt(rec, box):
    """맡긴 글은 띄운 `Agent` 호출의 것이고 자르지 않는다. 호출을 못 찾으면 그 기록의 첫 글이다."""
    long = "길다 " * 20000
    rec.use("Agent", "toolu_a1", {"description": "x", "prompt": long}, 10)
    rec.meta("a1", description="x", agentType="t", toolUseId="toolu_a1")
    rec.user("기록의 첫 글", 10.2, "a1")
    assert look(rec, "a1")["agent"]["prompt"] == long
    rec.use("Agent", "toolu_a2", {"description": "속", "prompt": "속에 맡긴 글"}, 11, "a1")
    rec.meta("a2", description="속", agentType="t", toolUseId="toolu_a2", parentAgentId="a1")
    rec.user("속의 첫 글", 11.2, "a2")
    assert look(rec, "a2")["agent"]["prompt"] == "속에 맡긴 글"
    rec.meta("a3", description="홀로", agentType="t", toolUseId="toolu_none")
    rec.user("기록의 첫 글", 12, "a3")
    assert look(rec, "a3")["agent"]["prompt"] == "기록의 첫 글"


def test_agent_prompt_is_found_once(rec, box, monkeypatch):
    """상세는 2초마다 묻는다 — 맡긴 글을 찾으러 본 기록을 그때마다 훑지 않는다."""
    rec.agent("a1", 10)
    look(rec, "a1")
    monkeypatch.setattr(bgtasks, "_call_prompt", lambda *a: pytest.fail("본 기록을 다시 훑었다"))
    rec.say("한다", 11, "a1")
    assert look(rec, "a1")["agent"]["prompt"] == "고친 곳을 읽어라"


def test_agent_detail_behind_a_huge_row(rec, box):
    """마지막 행이 꼬리(64KB)보다 크면(그림을 읽은 결과) 더 넓게 읽는다."""
    rec.agent("a1", 10)
    rec.say("그림을 본다", 11, "a1", stop="tool_use")
    rec.use("Read", "toolu_r", {"file_path": "/srv/u/a.png"}, 12, "a1")
    rec.result("toolu_r", {}, 13, "a1", text="x" * 200000)
    a = look(rec, "a1")["agent"]
    assert a["say"] == "그림을 본다" and a["recent"] == [["Read", "/srv/u/a.png", ms(12)]]


# ── 늘어난 바이트만 읽기 ──

@pytest.fixture
def reads(monkeypatch):
    """bgtasks 가 연 파일마다 읽은 바이트 수 — `(경로, 바이트)`."""
    log = []

    class F:
        def __init__(self, p, mode):
            self.p, self.f = p, builtins.open(p, mode)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

        def seek(self, n):
            return self.f.seek(n)

        def fileno(self):
            return self.f.fileno()

        def __iter__(self):
            for line in self.f:
                log.append((self.p, len(line)))
                yield line

    monkeypatch.setattr(bgtasks, "open", lambda p, mode="r": F(p, mode), raising=False)
    return log


def test_incremental(rec, reads):
    rec.shell("b1", 10)
    rec.run()
    assert sum(n for _p, n in reads) == os.path.getsize(rec.path)
    reads.clear()
    rec.run()
    assert reads == []
    before = os.path.getsize(rec.path)
    rec.shell("b2", 20)
    assert rec.ids() == ["b1", "b2"]
    assert sum(n for _p, n in reads) == os.path.getsize(rec.path) - before


def test_partial_last_line(rec):
    rec.shell("b1", 10)
    rec.run()
    data = open(rec.path, "rb").read()
    rec.note("b1", 20, "completed", "x completed (exit code 0)")
    full = open(rec.path, "rb").read()
    with open(rec.path, "r+b") as f:
        f.truncate(len(data) + 40)
    assert rec.ids() == ["b1"]
    with open(rec.path, "ab") as f:
        f.write(full[len(data) + 40:])
    assert rec.ids() == []


def test_truncated_file(rec):
    rec.shell("b1", 10)
    rec.shell("b2", 11)
    assert rec.ids() == ["b1", "b2"]
    with open(rec.path, "r+b") as f:
        f.truncate(0)
    rec.shell("b3", 20)
    assert rec.ids() == ["b3"]


def test_replaced_file(rec):
    rec.shell("b1", 10)
    assert rec.ids() == ["b1"]
    os.rename(rec.path, rec.path + ".old")
    for k in range(3):
        rec.shell(f"c{k}", 20 + k)
    assert rec.ids() == ["c0", "c1", "c2"]


def test_broken_rows_do_not_raise(rec):
    rec.shell("b1", 10)
    with open(rec.path, "a") as f:
        f.write('{"type":"user","toolUseResult":{"backgroundTaskId":\n[1,"Bash"]\n"Bash"\n'
                '{"type":"user","message":"Bash","toolUseResult":{"backgroundTaskId":7}}\n'
                '{"type":"assistant","message":{"content":[null,"Bash",{"type":"tool_use","name":"Bash","input":"x"}]}}\n'
                '{"type":"queue-operation","operation":"enqueue","content":"<task-notification"}\n')
    assert rec.ids() == ["b1"]


def test_memory_is_bounded_by_files(tmp_path, monkeypatch):
    monkeypatch.setattr(bgtasks, "_SESS", type(bgtasks._SESS)())
    monkeypatch.setattr(bgtasks, "FILES_MAX", 3)
    recs = []
    for k in range(4):
        (tmp_path / str(k)).mkdir()
        recs.append(Rec(tmp_path / str(k)))
        recs[k].agent("a1", 10)
        recs[k].run()
    assert list(bgtasks._SESS) == [recs[3].path]                        # 세션마다 파일 둘 — 셋을 넘으면 오래 안 본 세션부터 버린다
    assert recs[0].ids() == ["a1"]


def _together(*fns):
    """함께 시작해 다 끝날 때까지 기다린다 → 돌려준 값들. 스레드에서 난 예외는 여기서 다시 낸다."""
    out, gate = [None] * len(fns), threading.Barrier(len(fns))

    def go(k, fn):
        try:
            gate.wait(10)
            out[k] = fn()
        except BaseException as e:                                      # noqa: BLE001
            out[k] = e
    ts_ = [threading.Thread(target=go, args=(k, fn), daemon=True) for k, fn in enumerate(fns)]
    for t in ts_:
        t.start()
    for t in ts_:
        t.join(20)
        assert not t.is_alive()
    for x in out:
        if isinstance(x, BaseException):
            raise x
    return out


def _many(rec, n=40):
    rec.agent("a1", 5)
    for k in range(n):
        rec.shell(f"b{k}", 10 + k, agent="a1" if k % 2 else None)
        if k % 4 == 0:
            rec.note(f"b{k}", 100 + k, "completed", "x completed (exit code 0)")
    return ["a1"] + [f"b{k}" for k in range(n) if k % 4], {f"b{k}" for k in range(0, n, 4)}


def test_two_threads_read_one_session(rec, monkeypatch):
    """한 스레드가 파일을 반쯤 읽었을 때 다른 스레드가 같은 세션을 물어도 둘 다 온전한 표를 받는다."""
    live, ended = _many(rec)
    seen, other, hit = threading.Event(), threading.Event(), bgtasks._File._hit
    names = []

    def slow(self, line):
        if not seen.is_set():
            names.append(threading.current_thread())
            seen.set()
            other.wait(0.3)                                             # 잠금이 없으면 이 사이에 다른 스레드가 끼어든다
        elif threading.current_thread() is not names[0]:
            other.set()
        return hit(self, line)
    monkeypatch.setattr(bgtasks._File, "_hit", slow)

    def second():
        assert seen.wait(10)
        return rec.run()
    for r in _together(rec.run, second):
        assert [i["id"] for i in r["items"]] == live and set(r["ends"]) == ended
    assert not other.is_set()                                           # 둘째는 첫째가 읽은 것을 그대로 쓴다


def test_session_dropped_from_memory_while_being_read(tmp_path, monkeypatch):
    monkeypatch.setattr(bgtasks, "_SESS", type(bgtasks._SESS)())
    monkeypatch.setattr(bgtasks, "FILES_MAX", 1)
    recs = []
    for k in "xy":
        (tmp_path / k).mkdir()
        recs.append(Rec(tmp_path / k))
    (live, ended), _ = _many(recs[0]), _many(recs[1], 8)
    reading, dropped, read = threading.Event(), threading.Event(), bgtasks._File.read

    def slow(self, path):
        if path == recs[0].jsonl("a1") and not reading.is_set():        # 본 기록은 읽었고 하위 기록을 읽기 직전
            reading.set()
            assert dropped.wait(10)
        return read(self, path)
    monkeypatch.setattr(bgtasks._File, "read", slow)

    def other():
        assert reading.wait(10)
        r = recs[1].run()
        gone = recs[0].path not in bgtasks._SESS
        again = recs[0].run()                                           # 버려진 세션을 다시 물으면 새로 읽는다
        dropped.set()
        return gone, r, again
    a, (gone, b, again) = _together(recs[0].run, other)
    assert gone
    for r in (a, again, recs[0].run()):
        assert [i["id"] for i in r["items"]] == live and set(r["ends"]) == ended
    assert [i["id"] for i in b["items"]] == ["a1"] + [f"b{k}" for k in range(8) if k % 4]


# ── 이름 짓기(판단 4) — 시안 `src/t.cjs` 가 내는 이름과 같다(경로만 지었다) ──

@pytest.mark.parametrize("cmd, name, to", [
    ("bash /srv/u/.claude/jobs/02737ec4/tmp/bake.sh after siteA siteB > /srv/u/.claude/jobs/02737ec4/tmp/after.log 2>&1",
     "bash bake.sh after siteA siteB", "after.log"),
    ('R=/srv/u/.cache/check/1; P=$(pgrep -f "measure/req.mjs 10" | head -1); date; [ -n "$P" ] && timeout 590 tail --pid=$P -f /dev/null; date',
     "tail --pid=$P -f null", ""),
    ("cd /srv/u/.cache/mtree; python3 - <<'E'\np=\"specs/a.md\"; s=open(p).read()", 'python3 · p="specs/a.md"; s=open(p).read()', ""),
    ("for i in $(seq 1 400); do echo line $i; sleep 1; done", "for i in $(seq 1 400); do echo line $i; sleep 1; done", ""),
    ('SRC=/srv/u/personal timeout 900 python3 -m pytest $(grep -lE "batch|flow" tests/test_*.py | head -150) -q -x 2>&1',
     'python3 -m pytest $(grep -lE "batch|flow" test_*.py | head -150) -q -x', ""),
    ("python3 tests/live/copy_console.py 8231 /srv/u/tmp/tracker.db > /srv/u/tmp/copy.log 2>&1", "python3 copy_console.py 8231 tracker.db", "copy.log"),
    ("until [ -f /srv/u/after/4-requests.json ] || ! systemctl --user -q is-active req2; do sleep 5; done",
     "until [ -f 4-requests.json ] || ! systemctl --user -q is-active req2; do sleep 5; done", ""),
    ("sed -i 's|mkdir -p \"$OUT/$s\"$|x|' /srv/u/tmp/bake.sh; bash /srv/u/tmp/bake.sh before siteA", "bash bake.sh before siteA", "")])
def test_name_of(cmd, name, to):
    assert bgtasks.name_of(cmd) == name and bgtasks.out_to(cmd) == to


def test_name_of_odd_input():
    for c in ("", None, "   ", "\n"):
        assert bgtasks.name_of(c) == "" and bgtasks.out_to(c) == ""
    assert bgtasks.name_of("echo 'abc") == "echo 'abc"
    assert bgtasks.name_of('python3 -c "import a') == 'python3 -c "import a'
    assert bgtasks.name_of("cd /srv/u/repo") == "cd repo"
    assert bgtasks.name_of(">") == ">"                                  # 안 풀리면 첫 줄
    assert len(bgtasks.name_of("a" * 30000)) == 120                     # 긴 한 낱말도 늘어지지 않는다
    assert bgtasks.out_to("run 2>/dev/null") == "" and bgtasks.out_to("run >/dev/null 2>&1") == ""
    assert bgtasks.out_to("run >> /srv/u/a.log 2>&1 &") == "a.log"
