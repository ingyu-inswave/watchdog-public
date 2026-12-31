"""미리 짓기 프로세스 `prebuild_worker.py`(이슈 #20060 판 3 작업 4).

- 같은 본문 — 대상 화면마다 콘솔 안 `render_target` A → 짓기 프로세스 B → 다시 A′. A == A′ 일 때만 B 와 견준다(분 경계로
  A 가 흔들리면 다시). 캐시는 데워 두고 두 프로세스의 캐시 시계를 같은 때에 세운다(이슈 #20719 — 세션 목록의 신선 기한 10초가
  콘솔 그리기와 짓기 사이에 지나 짓기 쪽만 `stale` 을 냈다). 짓기 프로세스는 이 시험과 같은 임시 DB·캐시 자리를 보고, 시험 격리
  (루트 conftest 의 autouse 가 이 프로세스에서 덮은 값)를 같은 값으로 덮은 채 뜬다(`_BOOT`) — 덮는 값은 그리기 입력의 몫이지
  짓기 프로세스의 동작이 아니다.
- 틀 — 첫 틀은 지문, 꼴이 틀린 요청은 `ok: false` 로 답하고 계속 받는다, EOF 면 0 으로 나간다. 이것들은 덮지 않은 진짜
  들머리(`python3 prebuild_worker.py`)로 잰다.
- 막기 — DB 쓰기는 예외(`query_only`), 캐시 저장·갱신 걸기는 할 일 없음, 캐시 파일이 없으면 모으지 않고 `ok: false`.
- 메모리 — 대상을 다 지은 뒤 `/proc/<pid>/status` VmRSS 가 250MB 안(`-s` 로 값을 본다).
"""
import copy
import json
import os
import sqlite3
import struct
import subprocess
import sys
import time

import pytest

import cache
import changes
import config
import console
import gitlog
import merge_queue
import prebuild_worker
import repos
import tracker
import ui
from helpers import LiveConsole, drawn_between, freeze_ages, other_lines, same_body, settle_caches, still

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKER = os.path.join(REPO, "prebuild_worker.py")
ROW = {"id": "deadbeef", "kind": "background", "state": "working", "name": "#1 일"}
RSS_LIMIT_KB = 250 * 1024

# 시험 격리를 짓기 프로세스에도 — 루트 conftest 가 이 프로세스에서 덮은 그리기 입력을 같은 값으로 덮고 진짜 고리를 돈다.
# 함수(가짜 git·토큰)는 JSON 으로 못 옮겨 여기 적는다. 값은 `_patch_values` 가 실어 보낸다.
_BOOT = """
import json, os, sys
sys.path.insert(0, os.environ["PB_REPO"])
import prebuild_worker as pw
fin, fout = pw._claim_stdio()
pw.isolate()
import importlib, time, types
import cache, config, links, merge_queue, merge_worker, notify, ui
if os.environ.get("PB_CACHE_NOW"):       # 부른 시험이 캐시 시계를 세웠으면(`helpers.freeze_ages`) 여기도 같은 때에 세운다
    cache.time = types.SimpleNamespace(time=lambda now=float(os.environ["PB_CACHE_NOW"]): now, sleep=time.sleep, monotonic=time.monotonic)
ui._page_token = lambda: ""
notify.sink_health = lambda conn, now=None: None
notify._now = lambda: "2026-08-27T12:00:00"
links.branch_map_for = lambda repo: {}
links.worktree_index = lambda: {}
links.folder_map_for = lambda repo: {}
merge_worker._low_prio_prefix = lambda: []
merge_queue._git = lambda *a, **k: (1, "stubbed")
merge_queue._holiday_rc = lambda: 0
for dotted, val in json.loads(os.environ["PB_PATCH"]).items():
    mod, attr = dotted.rsplit(".", 1)
    setattr(importlib.import_module(mod), attr, tuple(val) if isinstance(val, list) else val)
config.MERGE_REPOS.clear()
config.MERGE_REPOS.update(json.loads(os.environ["PB_MERGE_REPOS"]))
import console      # 음성은 이 import 가 켠다(받아쓰기 도구가 있는 PC 에서만, 이슈 #20347) — 루트 conftest 처럼 그 뒤에 끈다
ui.set_voice(False)
ui.call_on = lambda: False      # 통화도 엔진이 깔린 PC 에서만 선다(이슈 #20876). 이 시험 프로세스에서는 통화 플러그인의 `tests/isolate.py` 가 끈다
sys.exit(pw.serve(fin, fout))
"""

# 루트 conftest 가 테스트마다 임시 자리로 돌리는 값(글자·튜플) — 짓기 프로세스에 같은 값을 심는다.
_PATCHED = (
    "config.MERGE_REPO_DEFAULT", "config.REPOS_GEN", "merge_queue.PUSH_REPO", "gitlog.GH_TO_KEY", "gitlog.KEY_TO_GH", "config.SELF_REPO",
    "config.TOKEN_PATH", "config.EXECUTOR_CONF_PATH", "config.SESSION_TOKEN_DIR", "config.SWEEP_KEEP_DIR",
    "config.SWEEP_STATE_PATH", "config.STOP_LOG_PATH", "config.SEARCH_DIR", "config.SELFCHECK_STATE_PATH",
    "config.SELFCHECK_SNAPSHOT_PATH", "config.PCS_STATE_PATH", "config.RETENTION_DIR", "config.RETENTION_LOG_PATH", "config.RETENTION_STATE_PATH",
    "config.PCRUN_SLOT_DIR", "config.PCRUN_OFF",
    "config.CODE_CACHE_ROOT", "config.CODE_LATEST_WORKTREE", "config.CODE_PREVIEW_ROOT", "config.NEUTRAL_DIR",
    "merge_worker.LOCK_PATH", "merge_worker.LOCK_DIR", "gatelog.DIR", "batch.SWEEP_KEEP_DIR", "batch.SWEEP_STATE_PATH",
    "issue_report.REPORTS_DIR", "issue_file.FILES_DIR", "project_file.FILES_DIR", "claude_run.JOBS_DIR",
    "talk.TALK_DIR", "talk.PROJECTS_DIR", "docs_page.INDEX_ROOT", "console.OPS_LOG", "issue_triage.LOG_PATH",
    "mainfix.DEFAULT_STATE",          # `/merge` 의 「main 점검」(이슈 #20277) — 빠지면 짓기 프로세스만 운영 기록을 읽는다
)


def _patch_values():
    import importlib
    out = {}
    for dotted in _PATCHED:
        mod, attr = dotted.rsplit(".", 1)
        out[dotted] = getattr(importlib.import_module(mod), attr)
    return out


class Worker:
    """짓기 프로세스 하나 — 틀을 주고받는다. `boot=True` 면 시험 격리를 덮은 들머리(`_BOOT`)로 띄운다."""

    def __init__(self, tmp_path, *, boot=False):
        env = dict(os.environ, WATCHDOG_TRACKER_DB=tracker.DB_PATH, WATCHDOG_CACHE_DIR=cache.CACHE_DIR,
                   PB_REPO=REPO)
        if boot:
            env["PB_CACHE_NOW"] = "" if cache.time is time else repr(cache.time.time())
            env["PB_PATCH"] = json.dumps(_patch_values())
            env["PB_MERGE_REPOS"] = json.dumps(copy.deepcopy(dict(config.MERGE_REPOS)))
            argv = [sys.executable, "-c", _BOOT]
        else:
            argv = [sys.executable, WORKER]
        self.err_path = tmp_path / f"worker-{time.monotonic_ns()}.err"
        self._err = open(self.err_path, "wb")
        self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._err,
                                  cwd=str(tmp_path), env=env)
        self.first = self.read()

    def read(self):
        head = self.p.stdout.read(4)
        assert len(head) == 4, f"틀 머리가 없다 — stderr:\n{self.stderr()}"
        (n,) = struct.unpack(">I", head)
        return json.loads(self.p.stdout.read(n))

    def send_raw(self, data):
        self.p.stdin.write(struct.pack(">I", len(data)) + data)
        self.p.stdin.flush()

    def ask(self, key, ctx):
        self.send_raw(json.dumps({"key": list(key), "ctx": ctx}).encode())
        return self.read()

    def rss_kb(self):
        with open(f"/proc/{self.p.pid}/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1])
        return None

    def close(self, timeout=10):
        if self.p.stdin and not self.p.stdin.closed:
            self.p.stdin.close()
        rc = self.p.wait(timeout)
        self._err.close()
        return rc

    def kill(self):
        if self.p.poll() is None:
            self.p.kill()
            self.p.wait(5)
        if not self._err.closed:
            self._err.close()

    def stderr(self):
        if not self._err.closed:
            self._err.flush()
        return self.err_path.read_text(errors="replace")


@pytest.fixture
def env(monkeypatch):
    """`test_render_target.env` 와 같은 바탕 — 이슈 하나, 데운 세션 캐시, 감시기 없음, 갱신 걸기 막음, 나이를 안 먹는 캐시. 내 메뉴 manifest 는
    플러그인을 실은 뒤의 모집단으로 맞춘다(기동의 `mymenu.warm` 꼴 — 짓기 프로세스도 `warm` 에서 그렇게 한다)."""
    monkeypatch.setattr(changes, "_W", None)
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "_agents_refresh_bg", lambda min_gap=0.0: None)
    for name in ("_MINE", "_HOME", "MANIFEST", "MANIFEST_URL"):
        monkeypatch.setattr(ui, name, getattr(ui, name))
    ui.set_mine(ui._MINE)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "미리 짓기 이슈", body="본문", state="doing", prio="high", size="M")
    finally:
        conn.close()
    saved = dict(console._agents_cache)
    console._agents_cache.update(rows={ROW["id"]: ROW}, at=freeze_ages(monkeypatch), err=None)
    try:
        yield iid
    finally:
        console._agents_cache.clear()
        console._agents_cache.update(saved)


def _keys(iid):
    """`test_render_target` 의 대상 넷(사내·크롬) + 칸(이슈 #20088) 넷 + 사외 접두·패널(크롬 끔) 갈래 둘. `/` 와 옛 「지금」
    조각은 대상이 아니다(#20145 판 2 — `/` 는 302, 조각은 빈 조각)."""
    plain = [(p, None, True, None) for p in ("/issues", "/merge", f"/issues/{iid}", "/field")]   # `/field` 는 이슈 #20242
    slots = [(p, None, "slot", None) for p in ("/issues", "/merge", f"/issues/{iid}", "/field")]
    return plain + slots + [("/issues", "/watchdog/c/alice", True, None), ("/merge", "/watchdog/c/alice", False, None)]


def _warm_routes(iid):
    """라우트를 한 번씩 지나 캐시 파일을 채운다(콘솔의 첫 방문 꼴 — 짓기 프로세스는 캐시를 채우지 않는다). 뒤에서 채우는 것은
    끝날 때까지 기다린다."""
    with LiveConsole() as lc:
        for path, _p, _c, _s in _keys(iid):
            assert lc.get(path)[0] == 200, path
    settle_caches()


def test_worker_body_is_console_body(env, tmp_path):
    iid = env
    _warm_routes(iid)
    w = Worker(tmp_path, boot=True)
    try:
        assert w.first == {"fp": prebuild_worker.fingerprint()}
        for key in _keys(iid):
            answers = []

            def direct(key=key):
                code, body = console.render_target(key, console.target_ctx(key))
                return code, still(body)

            def built(key=key, answers=answers):
                b = w.ask(key, console.target_ctx(key))
                assert b["ok"], (key, b.get("error"), w.stderr())
                answers.append(b)
                return b["code"], still(b["body"])
            a, got = drawn_between(direct, built, key)
            assert (answers[-1]["fp"], answers[-1]["stale"]) == (w.first["fp"], []), key
            same_body(a, got, key)
        rss = w.rss_kb()
        print(f"\n[짓기 프로세스 RSS] 대상 {len(_keys(iid))}개를 지은 뒤 VmRSS {rss} kB ({rss / 1024:.1f} MB)")
        assert rss < RSS_LIMIT_KB
        assert w.close() == 0
    finally:
        w.kill()


def test_worker_follows_first_registration_without_restart(env, tmp_path, monkeypatch):
    """등록 0 으로 뜬 콘솔에 첫 저장소를 더해도 재시작까지 이슈 상세가 「전체 기본 저장소가 없다」였다(이슈 #20089 발견 6).
    상세는 짓기 프로세스가 그리는데, 그 프로세스의 `config` 는 뜰 때 읽은 빈 기본 저장소 키와 등록 사전을 쥐고 있고
    콘솔의 `config.repos_reload()` 는 콘솔 프로세스에만 닿았다. 같은 프로세스의 판정(`repo_pick.state`)은 이미 맞다
    (`test_repo_add.py` 의 같은 이름 시험). 이슈의 저장소 판정은 이제 전체 기본을 안 따르므로(이슈 #20179 판 2) 상세에서 짓기
    프로세스의 등록 판에 기대는 자리는 저장소 칸이 빈 머지 요청 행의 브랜치 링크다(`links.of_request` — 빈 칸은
    `MERGE_REPO_DEFAULT`, 등록 사전에 없으면 링크가 없다). 그 행의 링크를 짓기 프로세스도 콘솔처럼 그리는지 잰다."""
    iid = env
    conn = tracker.connect()
    try:
        tracker.update(conn, iid, tags="repo:first")
        conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                     " VALUES(?,'',?,'main','초록','waiting','','2026-12-09T10:00:00','2026-12-09T10:00:00')",
                     (iid, f"i{iid}-first"))
        conn.commit()
    finally:
        conn.close()
    link = f"i{iid}-first"
    monkeypatch.setattr(config, "MERGE_REPO_DEFAULT", "")
    monkeypatch.setattr(config, "REPOS_GEN", 0)
    key = (f"/issues/{iid}", None, True, None)
    _warm_routes(iid)
    w = Worker(tmp_path, boot=True)
    try:
        got = w.ask(key, console.target_ctx(key))
        assert got["ok"], (got.get("error"), w.stderr())
        assert "등록되지 않은 저장소" in got["body"]
        # 등록의 쓰기 길(`repos.handle_api` — 더하기·묶기 뒤 `config.repos_reload()`)은 콘솔 프로세스에서 돈다
        folder = tmp_path / "first"
        folder.mkdir()
        assert repos.handle_api("add", {"key": "first", "github": "own/first", "base": "main"})[0] == 200
        assert repos.handle_api("bind", {"key": "first", "local_path": str(folder)})[0] == 200
        assert config.MERGE_REPO_DEFAULT == "first"
        ctx = console.target_ctx(key)
        want = console.render_target(key, ctx)[1]
        assert "등록되지 않은 저장소" not in want and f"first <code>{link}</code>" in want   # 콘솔이 직접 그리면 맞다
        got = w.ask(key, ctx)
        assert got["ok"], (got.get("error"), w.stderr())
        # 본문 전체 같음은 재지 않는다 — 상대 시각(「n분 전」)이 두 번 그리는 사이 분을 넘기면 갈린다(부하 아래 흔들림 실측)
        assert f"first <code>{link}</code>" in got["body"] and "등록되지 않은 저장소" not in got["body"], \
            other_lines(want, got["body"], ("콘솔", "짓기"))
    finally:
        w.kill()


def test_console_failing_cache_is_a_miss(env, tmp_path):
    """콘솔이 갱신 실패를 기억하는 캐시(ctx `fails`)는 파일이 있어도 miss — 낡음 알림은 콘솔만 그릴 수 있다. 실패가 없으면 짓는다."""
    iid = env
    _warm_routes(iid)
    w = Worker(tmp_path, boot=True)
    try:
        key = ("/issues", None, True, None)
        ctx = console.target_ctx(key)
        assert ctx["fails"] == [] and w.ask(key, ctx)["ok"]
        got = w.ask(key, dict(ctx, fails=["sl-list-0"]))
        assert not got["ok"] and got["miss"] == "sl-list-0", got
        assert w.ask(key, ctx)["ok"]          # 다음 요청의 ctx 로 다시 갈린다(앞 요청의 실패 이름이 남지 않는다)
    finally:
        w.kill()
    on = dict(ctx, dv=[1, 1])
    assert console._pb_state(on, 0) != console._pb_state(dict(on, fails=["sl-list-0"]), 0)


def test_cold_cache_is_not_filled(env, tmp_path, monkeypatch):
    """캐시 파일이 없으면 — `cache.cached` 자리도 `cached_nowait` 자리도 모으지 않고 `ok: false`(`miss`) 다. `cached_nowait`
    의 「모으는 중」 본문은 콘솔의 실패 기억(`cache.fail_info`, 프로세스 메모리)에 따라 꼴이 갈려 지어 두면 직접 그린 것과
    다르다(#20004 신선도 하네스 s2a). 어느 쪽이든 캐시 자리에 아무것도 쓰지 않는다(콘솔과 세대 표가 갈리는 자리)."""
    iid = env
    cold = tmp_path / "cold-cache"
    cold.mkdir()
    monkeypatch.setattr(cache, "CACHE_DIR", str(cold))
    w = Worker(tmp_path, boot=True)
    try:
        got = {key[0]: w.ask(key, console.target_ctx(key)) for key in _keys(iid)[:-2]}
        merge = got["/merge"]
        assert not merge["ok"] and merge["miss"].startswith("merge-push-pending-"), merge
        assert merge["error"].startswith("캐시 없음")
        flow = got["/issues"]
        assert not flow["ok"] and flow["miss"] == "sl-list-0", flow
        again = w.ask(("/issues", "/watchdog/c/alice", True, None),
                      console.target_ctx(("/issues", "/watchdog/c/alice", True, None)))   # miss 뒤에도 계속 받는다
        assert again["ok"] or again.get("miss"), again
        assert w.close() == 0
    finally:
        w.kill()
    assert os.listdir(cold) == []


def _isolated(code, tmp_path):
    """`isolate()` 를 건 새 파이썬에서 `code` 를 돌려 마지막 줄 JSON 을 준다(시험 프로세스의 모듈은 안 바꾼다)."""
    script = ("import json, os, sys\nsys.path.insert(0, os.environ['PB_REPO'])\nimport prebuild_worker as pw\n"
              "pw.isolate()\n" + code)
    env = dict(os.environ, WATCHDOG_TRACKER_DB=tracker.DB_PATH, WATCHDOG_CACHE_DIR=cache.CACHE_DIR, PB_REPO=REPO)
    r = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, cwd=str(tmp_path),
                       timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_db_writes_raise_in_worker(env, tmp_path):
    """짓기 프로세스의 DB 연결은 읽기 전용이다 — `tracker.connect()` 로 연 연결의 쓰기는 예외, DB 는 그대로. 메모리 DB 는
    쓸 수 있다(import 때 플러그인 표 검사가 쓴다)."""
    iid = env
    with sqlite3.connect(tracker.DB_PATH) as c:
        before = c.execute("SELECT title FROM issue WHERE id=?", (iid,)).fetchone()[0]
    out = _isolated(f"""
import sqlite3, tracker
conn = tracker.connect()
try:
    conn.execute("UPDATE issue SET title='바뀜' WHERE id={iid}")
    conn.commit()
    err = ""
except sqlite3.OperationalError as e:
    err = str(e)
qo = conn.execute("PRAGMA query_only").fetchone()[0]
mem = sqlite3.connect(":memory:")
mem.execute("CREATE TABLE t(x)")
print(json.dumps({{"err": err, "qo": qo}}))
""", tmp_path)
    assert out == {"err": "attempt to write a readonly database", "qo": 1}
    with sqlite3.connect(tracker.DB_PATH) as c:
        assert c.execute("SELECT title FROM issue WHERE id=?", (iid,)).fetchone()[0] == before


def test_cache_writes_are_noops_in_worker(tmp_path):
    """`save`·`invalidate` 는 할 일 없음, `_refresh_async` 는 갱신 스레드 없이 이름만 적는다, `cached` 는 파일이 없거나
    `fresh` 면 모으지 않고 `CacheMiss`, 파일이 있으면 낡아도 그 값(갱신은 이름만)."""
    cache.save("pb-present", [1, 2])
    old = time.time() - 3600
    os.utime(os.path.join(cache.CACHE_DIR, "pb-present.json"), (old, old))
    with open(os.path.join(cache.CACHE_DIR, "pb-present.json"), "r+") as f:     # 나이는 본문 ts 가 정한다
        doc = json.load(f)
        doc["ts"] = old
        f.seek(0)
        json.dump(doc, f)
        f.truncate()
    out = _isolated("""
import threading, cache
calls = []
def fetch():
    calls.append(1)
    return ["새 값"]
cache.save("pb-new", [1])
cache.invalidate("pb-present")
n0 = threading.active_count()
cache._refresh_async("pb-x", fetch)
miss = fresh = ""
try:
    cache.cached("pb-absent", fetch)
except pw.CacheMiss as e:
    miss = e.name
try:
    cache.cached("pb-present", fetch, True)
except pw.CacheMiss as e:
    fresh = e.name
rows, age, err, refreshing = cache.cached("pb-present", fetch)
print(json.dumps({"files": sorted(os.listdir(cache.CACHE_DIR)), "threads": threading.active_count() - n0,
                  "stale": sorted(pw._STALE), "miss": miss, "fresh": fresh, "rows": rows, "refreshing": refreshing,
                  "calls": len(calls)}))
""", tmp_path)
    assert out == {"files": ["pb-present.json"], "threads": 0, "stale": ["pb-present", "pb-x"], "miss": "pb-absent",
                   "fresh": "pb-present", "rows": [1, 2], "refreshing": True, "calls": 0}


class _Real(Worker):
    """덮지 않은 진짜 들머리 — `python3 prebuild_worker.py`."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path, boot=False)


def test_frames_on_real_entry(tmp_path):
    """첫 틀은 지문 하나, 꼴이 틀린 요청(JSON 아님·칸 없음·대상 아님)은 `ok: false` 로 답하고 계속 받는다, EOF 면 0."""
    w = _Real(tmp_path)
    try:
        assert w.first == {"fp": prebuild_worker.fingerprint()}
        fp = w.first["fp"]
        w.send_raw(b"\xff not json")
        bad = w.read()
        assert bad["ok"] is False and bad["fp"] == fp and bad["error"].startswith("요청 꼴")
        w.send_raw(json.dumps({"key": "/issues"}).encode())
        assert w.read()["ok"] is False
        w.send_raw(json.dumps({"key": ["/issues", None], "ctx": {}}).encode())
        assert w.read()["ok"] is False
        nt = w.ask(("/code", None, True, None), {"stamp": ["b", 0]})
        assert nt["ok"] is False and nt["error"].startswith("ValueError") and nt["fp"] == fp
        assert w.close() == 0
        assert "Traceback" not in w.stderr()
    finally:
        w.kill()


@pytest.mark.parametrize("key", [["/issues", None, True], ["/issues", None, True, None, 1], ["/issues", None, True, 3]])
def test_handle_wants_four_part_key(key):
    """열쇠는 `(경로, 사외 접두, 꼴, 범위)` 넷이다(이슈 #20179 판 4) — 셋짜리(옛 콘솔)·다섯짜리, 범위가 글·None 이 아닌 것은 꼴이 틀렸다."""
    got = prebuild_worker.handle(json.dumps({"key": key, "ctx": {}}).encode(), "fp")
    assert got["ok"] is False and got["error"].startswith("요청 꼴")


def test_eof_right_after_start_exits_zero(tmp_path):
    w = _Real(tmp_path)
    try:
        assert "fp" in w.first
        assert w.close() == 0
    finally:
        w.kill()


def test_truncated_frame_exits_nonzero(tmp_path):
    """틀 중간에 끝나면 경계를 잃은 것이라 답 하나(`ok: false`)를 내고 1 로 나간다 — 콘솔이 새로 띄운다."""
    w = _Real(tmp_path)
    try:
        w.p.stdin.write(struct.pack(">I", 100) + b"{")
        w.p.stdin.close()
        last = w.read()
        assert last["ok"] is False and last["error"].startswith("틀")
        assert w.close() == 1
    finally:
        w.kill()


def test_frame_helpers_round_trip():
    import io
    buf = io.BytesIO(prebuild_worker.encode_frame({"a": "한글"}) + prebuild_worker.encode_frame([1]))
    assert json.loads(prebuild_worker.read_frame(buf)) == {"a": "한글"}
    assert json.loads(prebuild_worker.read_frame(buf)) == [1]
    assert prebuild_worker.read_frame(buf) is None
    with pytest.raises(prebuild_worker.FrameError):
        prebuild_worker.read_frame(io.BytesIO(struct.pack(">I", prebuild_worker.MAX_FRAME + 1)))
