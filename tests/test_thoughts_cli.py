"""`bin/thoughts` — 세션이 「아이디어」를 읽는 명령(이슈 #20744). 자식 프로세스로 부르고 폴더 넷을 `tmp_path` 로 돌린다."""
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import time

import pytest

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CMD = os.path.join(WD, "bin", "thoughts")
# 날짜 경계를 재려면 시간대가 기계를 따라가면 안 된다. `KST-9` 는 tzdata 없이도 UTC+9 다.
TZ = "KST-9"
KST_OFFSET = 9 * 3600


def kst(y, mo, d, h=0, mi=0, s=0):
    """KST 로 적은 시각의 epoch 초."""
    import calendar
    return calendar.timegm((y, mo, d, h, mi, s)) - KST_OFFSET


def rid(n):
    return f"{n:032x}"


class Store:
    def __init__(self, root):
        self.root = root
        self.quick, self.recs, self.memos = root / "quick", root / "app-rec", root / "memos"

    def env(self, **more):
        env = dict(os.environ, TZ=TZ, HOME=str(self.root / "home"), WATCHDOG_HOME=str(self.root / "wd"),
                   WATCHDOG_QUICK_DIR=str(self.quick), WATCHDOG_APP_REC_DIR=str(self.recs),
                   WATCHDOG_AUDIO_INBOX_DIR=str(self.root / "inbox"), WATCHDOG_MEMOS_DIR=str(self.memos),
                   WATCHDOG_PLUGINS="meetings")
        env.update(more)
        return env

    def run(self, *args, **more):
        return subprocess.run([sys.executable, CMD, *args], env=self.env(**more), capture_output=True, text=True, timeout=60)

    def done(self, n, at, text, secs=21, memos=(), **more):
        d = self.quick / rid(n)
        d.mkdir(parents=True)
        (d / "text.txt").write_text(text, encoding="utf-8")
        (d / "meta.json").write_text(json.dumps(
            {"id": rid(n), "at": at, "secs": secs, "arrived": at + secs if secs else at, "made": at + 60, "phone": "p",
             "ext": ".ogg", "memos": [{"mid": m, "at": at + 100, "who": "edge03"} for m in memos], **more}), encoding="utf-8")

    def waiting(self, n, at, state, why="", kind="quick", got=10):
        d = self.recs / rid(n)
        d.mkdir(parents=True)
        (d / "rec.json").write_text(json.dumps(
            {"id": rid(n), "sha256": "0" * 64, "size": 10, "name": "x.ogg", "title": "", "kind": kind, "src": kind,
             "at": time.strftime("%y%m%d_%H%M%S", time.gmtime(at + KST_OFFSET)), "ext": ".ogg", "phone": "p",
             "created": at + 5, "updated": at + 5, "state": state, "got": got, "tries": 0, "why": why, "doc": ""}),
            encoding="utf-8")

    def tool(self):
        """글로 바꾸는 도구가 깔린 척한다(`recdoor.tool_ok`)."""
        v = self.root / "wd" / "spk-venv"
        (v / "lib/python3.12/site-packages/faster_whisper").mkdir(parents=True)
        (v / "bin").mkdir()
        (v / "bin/python").write_text("#!/bin/sh\n")
        (v / "bin/python").chmod(0o755)

    def memo(self, mid):
        d = self.memos / mid
        d.mkdir(parents=True)
        (d / "meta.json").write_text(json.dumps({"status": "완료"}), encoding="utf-8")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path)


def test_since_until_are_local_days(store):
    store.done(1, kst(2026, 12, 20, 23, 59, 59), "스무날 밤")
    store.done(2, kst(2026, 12, 21, 0, 0, 0), "스무하루 첫")
    store.done(3, kst(2026, 12, 26, 23, 59, 59), "스무엿새 끝", secs=185)
    store.done(4, kst(2026, 12, 27, 0, 0, 0), "이레 첫", secs=None)
    p = store.run("--since", "2026-12-21", "--until", "2026-12-26")
    assert (p.returncode, p.stderr) == (0, "")
    assert p.stdout == (f"## 2026-12-21 00:00 (21초) · {rid(2)}\n스무하루 첫\n\n"
                        f"## 2026-12-26 23:59 (3분 5초) · {rid(3)}\n스무엿새 끝\n")
    every = store.run().stdout
    assert [every.index(w) for w in ("스무날 밤", "스무하루 첫", "스무엿새 끝", "이레 첫")] == sorted(
        every.index(w) for w in ("스무날 밤", "스무하루 첫", "스무엿새 끝", "이레 첫"))
    assert f"## 2026-12-27 00:00 · {rid(4)}\n" in every          # 길이를 모르면 괄호를 안 단다
    none = store.run("--since", "2027-01-01")
    assert (none.returncode, none.stdout) == (0, "그 사이에 녹음한 아이디어가 없다\n")


def test_without_the_tool_it_does_not_promise_a_turn(store):
    """도구가 없으면 차례는 안 온다 — 화면과 같이 못 옮겼다고 말한다."""
    store.waiting(1, kst(2026, 12, 26, 14, 0), "queued")
    p = store.run()
    assert "(글로 못 옮김 — 글로 바꾸는 도구가 이 PC 에 없다)" in p.stdout and "차례를" not in p.stdout
    assert json.loads(store.run("--json").stdout)[0]["state"] == "failed"


def test_pending_and_failed_are_said(store):
    store.tool()
    at = kst(2026, 12, 26, 14, 0)
    store.done(1, at, "다 된 글")
    store.waiting(2, at + 60, "text")
    store.waiting(3, at + 120, "failed", why="empty")
    store.waiting(4, at + 180, "receiving", got=5)
    store.waiting(5, at + 240, "queued")
    store.waiting(1, at, "text")                        # 글은 생겼는데 받은 자리가 아직 `done` 이 아니다
    store.waiting(6, at + 300, "queued", kind="memo")    # 메모와 회의 녹음은 안 나온다
    store.waiting(7, at + 360, "queued", kind="meeting")
    store.waiting(8, at + 420, "done")
    store.waiting(9, at + 480, "deleted")
    p = store.run()
    assert p.returncode == 0, p.stderr
    assert p.stdout.count("## ") == 5
    assert p.stdout.count(rid(1)) == 1 and "다 된 글" in p.stdout
    for word in ("(글로 옮기는 중)", "(글로 못 옮김 — 말소리가 없다)", "(받는 중 50%)", "(차례를 기다린다)"):
        assert word in p.stdout, word
    assert not any(rid(n) in p.stdout for n in (6, 7, 8, 9))


def test_a_call_is_marked(store):
    store.done(1, kst(2026, 12, 21, 9), "혼잣말")
    store.done(2, kst(2026, 12, 21, 10), "나: 하나", secs=190, kind="call", ext="")
    assert [ln for ln in store.run().stdout.splitlines() if ln.startswith("##")] == [f"## 2026-12-21 09:00 (21초) · {rid(1)}", f"## 2026-12-21 10:00 (3분 10초) 통화 · {rid(2)}"]
    assert [i["call"] for i in json.loads(store.run("--json").stdout)] == [False, True]


def test_json_shape(store):
    at = kst(2026, 12, 26, 14, 32)
    store.memo("20261226-150000")
    store.done(1, at, "글", memos=("20261226-150000", "20261226-160000"))     # 뒤의 것은 지운 메모다
    store.waiting(2, at + 60, "failed", why="empty")
    p = store.run("--json")
    assert p.returncode == 0, p.stderr
    got = json.loads(p.stdout)
    assert got == [
        {"id": rid(1), "at": "2026-12-26T14:32:00+09:00", "secs": 21, "state": "done", "call": False, "text": "글",
         "memos": [{"mid": "20261226-150000", "at": "2026-12-26T14:33:40+09:00", "who": "edge03"}]},
        {"id": rid(2), "at": "2026-12-26T14:33:00+09:00", "secs": None, "state": "failed", "call": False, "text": "", "memos": []}]
    empty = store.run("--json", "--since", "2027-01-01")
    assert (empty.returncode, json.loads(empty.stdout)) == (0, [])


@pytest.mark.parametrize("args", [("--since", "어제"), ("--until", "2026-13-01"), ("--since", "2026/12/21")])
def test_bad_date_is_2(store, args):
    p = store.run(*args)
    assert (p.returncode, p.stdout) == (2, "")
    assert "YYYY-MM-DD" in p.stderr


def test_plugin_off_is_1(store):
    store.done(1, kst(2026, 12, 26), "글")
    p = store.run(WATCHDOG_PLUGINS="")
    assert (p.returncode, p.stdout) == (1, "")
    assert "회의록 플러그인이 꺼져 있다" in p.stderr


def _snapshot(root):
    return sorted((str(p.relative_to(root)), p.lstat().st_mtime_ns, p.lstat().st_size) for p in root.rglob("*"))


def test_writes_nothing(store):
    at = kst(2026, 12, 26, 14, 0)
    store.memo("20261226-150000")
    store.done(1, at, "글", memos=("20261226-150000",))
    store.waiting(2, at + 60, "queued")
    before = _snapshot(store.root)
    for args in ((), ("--json",), ("--since", "2027-01-01")):
        assert store.run(*args).returncode == 0
    assert _snapshot(store.root) == before


def test_watchdog_runs_it(store):
    """안내가 적는 꼴(`watchdog thoughts --since …`)이 그대로 돈다."""
    store.done(1, kst(2026, 12, 26, 9, 0), "아침 생각")
    p = subprocess.run([os.path.join(WD, "bin", "watchdog"), "thoughts", "--since", "2026-12-26"], env=store.env(),
                       capture_output=True, text=True, timeout=60)
    assert p.returncode == 0 and "아침 생각" in p.stdout, p.stderr


def _hook():
    """세션 시작 안내를 짓는 훅 — 파일명에 하이픈이 있어 경로로 싣는다."""
    path = os.path.join(WD, "claude-plugin", "hooks", "session-issue-context.py")
    spec = importlib.util.spec_from_loader("thoughts_context_hook",
                                           importlib.machinery.SourceFileLoader("thoughts_context_hook", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_session_context_names_the_command_only_with_recordings(tmp_path, monkeypatch):
    hook = _hook()
    issue, chat = "★ #1 [open] 제목 (attach)\n", "★ #2 [open] 대화 (attach) [대화]\n"
    closed = "★ #3 [done] 제목 (attach)\n"
    monkeypatch.delenv("WATCHDOG_QUICK_DIR", raising=False)
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wd"))
    assert not any("watchdog thoughts" in hook.build_context(c) for c in (issue, chat))
    (tmp_path / "wd" / "quick").mkdir(parents=True)
    for listed in (issue, chat):
        assert "`watchdog thoughts --since <날짜>`" in hook.build_context(listed), listed
    assert "watchdog thoughts" not in hook.build_context(closed)
    monkeypatch.setenv("WATCHDOG_QUICK_DIR", str(tmp_path / "elsewhere"))
    assert "watchdog thoughts" not in hook.build_context(issue)
