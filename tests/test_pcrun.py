"""무거운 실행 보내기(`pcrun`, 이슈 #20228 판 3) — 고르기·자리·대체·취소와 다시 보내기."""
import base64, fcntl, io, json, os, subprocess, tarfile, threading
import pytest
import config, pcrun, pcs, pcsnap

SHA = "a" * 40

def _pc(name, *, slots=2, ssh=None, takes=True, codes=(), rank=1):
    return {"name": name, "ssh": ssh or f"user@{name}.example", "slots": slots, "rank": rank, "takes": takes,
            "reasons": [{"code": c, "text": f"{c} 글"} for c in codes], "only_on_power": 0, "only_on_net": "", "jobs": "run"}

def test_free_for_keeps_the_merge_place():
    runs = [{"pc": "a", "state": "running", "caller": "session"}]
    a = _pc("a", slots=2)
    assert pcrun.free_for(a, "session", runs) == 0 and pcrun.free_for(a, "merge", runs) == 1
    assert pcrun.free_for(_pc("a", slots=1), "batch", []) == 0 and pcrun.free_for(_pc("a", slots=1), "merge", []) == 1
    assert pcrun.free_for(a, "merge", runs + [{"pc": "a", "state": "running", "caller": "merge"}]) == 0
    assert pcrun.free_for(a, "session", [{"pc": "a", "state": "queued", "caller": "session"}]) == 1

def test_candidates_rank_takes_skip_and_pick():
    b = [_pc("t", ssh="local", rank=1), _pc("pc-b", rank=2), _pc("pc-c", rank=3, takes=False, codes=("power",)), _pc("y", rank=4)]
    assert [p["name"] for p in pcrun.candidates(b, [], "session")] == ["t", "pc-b", "y"]
    assert [p["name"] for p in pcrun.candidates(b, [], "session", pick="y", skip={"pc-b"})] == ["y", "t"]
    assert [p["name"] for p in pcrun.candidates(b, [], "session", pick="pc-c")] == ["t", "pc-b", "y"]   # 안 받으면 고르기로

def test_plain_breaks_gate_marks():
    assert "판정 : 초록" not in pcrun.plain("판정 : 초록") and pcrun.infra_line("a : b").endswith("(exit 69)")

def test_tower_slot_merge_place_and_others(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PCRUN_SLOT_DIR", str(tmp_path))
    m = pcrun.tower_slot("merge", 3, wait_s=0)
    assert m is not None and pcrun.tower_slot("merge", 3, wait_s=0) is None
    a, b = pcrun.tower_slot("session", 3, wait_s=0), pcrun.tower_slot("batch", 3, wait_s=0)
    assert a and b and pcrun.tower_slot("session", 3, wait_s=0) is None
    assert pcrun.tower_slot("session", 1, wait_s=0) is None
    for f in (m, a, b):
        f.close()

def test_heavy_slot_and_the_old_slots_keep_each_other_out(tmp_path, monkeypatch):
    """한 줄의 잠금(`heavy.lock`, 이슈 #20701) — 줄은 혼자 쥐고 옛 자리들은 함께 쥔다."""
    monkeypatch.setattr(config, "PCRUN_SLOT_DIR", str(tmp_path))
    old = pcrun.tower_slot("session", 4, wait_s=0)
    assert pcrun.heavy_slot(wait_s=0) is None
    old.close()
    heavy = pcrun.heavy_slot(wait_s=0)
    assert heavy is not None and pcrun.heavy_slot(wait_s=0) is None
    assert pcrun.tower_slot("merge", 4, wait_s=0) is None and pcrun.tower_slot("session", 4, wait_s=0) is None
    heavy.close()
    a, b = pcrun.tower_slot("merge", 4, wait_s=0), pcrun.tower_slot("session", 4, wait_s=0)
    assert a and b                                  # 옛 자리끼리는 서로 안 막는다
    a.close()
    assert pcrun.heavy_slot(wait_s=0) is None       # 하나라도 남으면 줄은 못 쥔다
    b.close()
    with pcrun.gate_mark():
        assert pcrun.heavy_slot(wait_s=0) is None
    pcrun.heavy_slot(wait_s=0).close()


def test_full_old_slots_do_not_keep_the_line_out(tmp_path, monkeypatch):
    """옛 자리를 못 잡은 쪽은 `heavy.lock` 도 놓는다 — 기다리는 동안 쥐고 있으면 줄이 굶는다."""
    monkeypatch.setattr(config, "PCRUN_SLOT_DIR", str(tmp_path))
    m = open(pcrun.slot_path("M"), "a+")
    fcntl.flock(m, fcntl.LOCK_EX)                   # 머지 워커의 로컬 폴백은 `M` 만 쥔다
    seen = []

    def sleep(_s):
        f = pcrun.heavy_slot(wait_s=0)
        seen.append(f is not None)
        if f:
            f.close()
    t = iter(range(10))
    assert pcrun.tower_slot("merge", 4, wait_s=2, clock=lambda: next(t), sleep=sleep) is None
    assert seen and all(seen)
    m.close()


def test_gate_mark_waits_then_refuses(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PCRUN_SLOT_DIR", str(tmp_path))
    heavy = pcrun.heavy_slot(wait_s=0)
    ran = []
    with pytest.raises(pcrun.HeavyBusy):
        with pcrun.gate_mark(wait_s=0.2):
            ran.append(1)
    assert not ran and not pcrun.gate_on()            # 못 돌았으면 표지도 남기지 않는다
    release = threading.Timer(0.2, heavy.close)
    release.start()
    with pcrun.gate_mark(wait_s=5):
        ran.append(1)
        assert pcrun.gate_on() and pcrun.heavy_slot(wait_s=0) is None
    release.join()
    assert ran == [1]
    pcrun.heavy_slot(wait_s=0).close()


def test_gate_mark_runs_when_the_lock_file_cannot_open(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "PCRUN_SLOT_DIR", str(tmp_path))
    (tmp_path / "heavy.lock").mkdir()
    ran = []
    with pcrun.gate_mark(wait_s=0):
        ran.append(pcrun.gate_on())
    assert ran == [True]


def _holder(w, repo):
    """`repo` 에서 종류 명령이 도는 동안 줄이 `heavy.lock` 을 못 쥐는지 잰다."""
    got = []
    local = w.local

    def spy(argv, cwd, env, *, low_prio):
        f = pcrun.heavy_slot(wait_s=0)
        got.append(f is None)
        if f:
            f.close()
        return local(argv, cwd, env, low_prio=low_prio)
    w.local = spy
    return got


def test_running_here_shares_the_heavy_lock(repo):
    w = World([])                                    # 받는 PC 가 없어 부른 자리에서 돈다
    got = _holder(w, repo)
    rc, out = _go(w, repo, "session")
    assert rc == 0 and got == [True] and "여기서 돈다" in out and "차례" not in out
    pcrun.heavy_slot(wait_s=0).close()               # 끝나면 놓는다


def test_running_here_waits_for_the_line_run_on_the_tower(repo):
    heavy = pcrun.heavy_slot(wait_s=0)
    w = World([])
    sleep = w.sleep
    w.sleep = lambda s: (sleep(s), heavy.close() if w.t >= 30 else None)
    rc, out = _go(w, repo, "session")
    assert rc == 0 and w.t >= 30 and out.count("줄에서 차례를 받은 실행이 끝나기를 기다린다") == 1


def test_running_here_gives_up_at_the_deadline_while_the_line_holds_the_tower(repo):
    heavy = pcrun.heavy_slot(wait_s=0)
    w = World([])
    rc, out = _go(w, repo, "session", deadline=600)
    assert rc == 69 and not [c for c in w.calls if c[0] == "local"] and w.ledger["state"] == "failed"
    assert "차례를 받은 실행이 마감 안에 안 끝났다" in out
    heavy.close()


def test_tower_slot_works_without_a_heavy_lock_file(tmp_path, monkeypatch):
    """`heavy.lock` 을 못 여는 머신에서도 옛 자리는 잡힌다 — 못 연 것과 남이 쥔 것을 가른다."""
    monkeypatch.setattr(config, "PCRUN_SLOT_DIR", str(tmp_path))
    (tmp_path / "heavy.lock").mkdir()                    # 디렉터리라 열리지 않는다(root 로 돌아도 진다)
    m, a = pcrun.tower_slot("merge", 2, wait_s=0), pcrun.tower_slot("session", 2, wait_s=0)
    assert m and a and pcrun.tower_slot("session", 2, wait_s=0) is None
    m.close(); a.close()


def test_candidates_without_tower_drops_the_tower_slots():
    b = [_pc("t", ssh="local", rank=1), _pc("pc-b", rank=2)]
    assert [p["name"] for p in pcrun.candidates(b, [], "session", tower=False)] == ["pc-b"]
    assert [p["name"] for p in pcrun.candidates(b, [], "session", pick="t", tower=False)] == ["pc-b"]
    assert [p["name"] for p in pcrun.candidates(b, [], "session")] == ["t", "pc-b"]       # 칸이 없으면 그대로

def test_candidates_put_crowded_pcs_last_and_rank_breaks_ties():
    """도는 실행이 없는 PC, 안 바쁜 PC, 등록부 차례 순이다(이슈 #20545·#2596). 머지 몫으로 비워 둘 때 타워에서도 도는 종류는 타워뿐이다."""
    t, b, c = _pc("t", ssh="local", rank=1), _pc("pc-b", rank=2), _pc("pc-c", rank=3)
    names = lambda *a, **k: [p["name"] for p in pcrun.candidates(*a, **k)]
    hot = [{**t, "crowded": True}, b, c]
    assert names(hot, [], "session") == ["pc-b", "pc-c", "t"] and names(hot, [], "batch") == ["pc-b", "pc-c", "t"]
    assert names([{**p, "crowded": True} for p in (t, b, c)], [], "session") == ["pc-b", "pc-c", "t"]   # 실행 없는 PC 의 부하는 여운이다
    assert names([t, b, c], [], "session") == ["t", "pc-b", "pc-c"]          # 다 한가하면 등록부 차례
    assert names(hot, [], "session", pick="t") == ["t", "pc-b", "pc-c"]
    assert names(hot[:2], [], "session", merge_soon=True) == ["t"]           # 머지가 곧 쓴다 — 하나뿐인 다른 PC 는 후보가 아니다
    assert names([{**t, "takes": False}, b], [], "session", pick="pc-b", merge_soon=True) == []
    assert names([b, c], [], "merge", merge_soon=True) == ["pc-b", "pc-c"]
    assert names([t, {**b, "crowded": True}, c], [], "merge", tower=False, merge_soon=True) == ["pc-c", "pc-b"]
    busy = [{"pc": "pc-b", "state": "running", "caller": "session"}]
    assert names([{**t, "crowded": True}, b], busy, "session") == ["t"]      # 자리가 없으면 바빠도 타워다


def test_full_test_leaves_one_pc_for_a_coming_merge():
    """게이트는 한 번에 하나다 — 머지가 곧 와도 한 대만 비우고, 둘 다 비었으면 앞 차례를 남긴다(결정 20545.4)."""
    t, b, c = {**_pc("t", ssh="local", rank=1, slots=4), "crowded": True}, _pc("pc-b", rank=2, slots=3), _pc("pc-c", rank=3, slots=3)
    names = lambda runs, board=(t, b, c), **k: [p["name"] for p in pcrun.candidates(board, runs, "session", merge_soon=True, **k)]
    on = lambda pc, caller, state="running": {"pc": pc, "state": state, "caller": caller}
    assert names([])[0] == "pc-c" and names([], board=({**t, "crowded": False}, b, c))[0] == "t"
    assert names([on("pc-b", "merge")]) == ["pc-c", "t"] and names([on("pc-c", "merge")]) == ["pc-b", "t"]   # 게이트가 도는 PC 와는 안 겹친다
    assert names([on("pc-b", "session")]) == ["pc-b", "t"]                    # pc-c 가 하나 남은 빈 PC 다 — 이미 쓰는 쪽에만 더 간다
    assert names([on("pc-b", "merge"), on("pc-c", "batch")]) == ["pc-c", "t"]
    assert names([on("pc-c", "merge", "queued")]) == ["pc-b", "t"]            # 비켜 달라고 기다리는 게이트의 PC 도 안 쓴다
    assert names([], board=(t, b, {**c, "takes": False})) == ["t"]
    assert names([], skip={"pc-c"}) == ["t"]                                  # 이 실행을 거절한 PC 는 게이트도 거절할 수 있다


def test_an_empty_pc_comes_before_one_that_is_running_something():
    """막 게이트를 끝내 부하가 남은 빈 PC 와, 코어가 많아 안 바쁨으로 읽히지만 시험이 도는 PC — 빈 쪽이다(12-21 머지 3108). 머지만이 아니라
    세션과 배치도 같고(결정 2596.1), 타워는 실행 행이 없어도 바쁘면 도는 것으로 친다."""
    b, c = {**_pc("pc-b", rank=2), "crowded": True}, _pc("pc-c", rank=3)
    names = lambda runs, priority: [p["name"] for p in pcrun.candidates([b, c], runs, priority, tower=False)]
    busy = [{"pc": "pc-c", "state": "running", "caller": "session"}]
    assert names(busy, "merge") == ["pc-b", "pc-c"]
    assert names([{**busy[0], "state": "queued"}], "merge") == ["pc-c", "pc-b"]          # 아직 안 도는 것은 안 센다
    assert names([*busy, {**busy[0], "pc": "pc-b"}], "merge") == ["pc-c", "pc-b"]        # 둘 다 돌면 안 바쁜 쪽
    roomy = [b, {**c, "slots": 3}]
    assert {pcrun.candidates(roomy, busy, p, tower=False)[0]["name"] for p in ("session", "batch")} == {"pc-b"}
    t = {**_pc("t", ssh="local", rank=1, slots=4), "crowded": True}
    for p in ("merge", "session", "batch"):
        assert [x["name"] for x in pcrun.candidates([t, *roomy], busy, p)] == ["pc-b", "pc-c", "t"]


def test_idle_pc_only_when_the_tower_is_busy_and_a_pc_is_really_free():
    t, b = {**_pc("t", ssh="local", rank=1), "crowded": True}, {**_pc("pc-b", rank=2), "sample": {"mem_avail": 12000 << 20}}
    assert pcrun.idle_pc([t, b], [], 8192) == ("pc-b", "")
    assert pcrun.idle_pc([{**t, "crowded": False}, b], [], 8192)[0] == ""
    over = _pc("t", ssh="local", takes=False, codes=("busy",))
    assert pcrun.idle_pc([over, b], [], 8192) == ("pc-b", "")
    assert pcrun.idle_pc([t, b], [], 8192, merge_soon=True) == ("", pcrun.KEPT)
    c = {**b, "name": "pc-c", "rank": 3}
    assert pcrun.idle_pc([t, b, c], [], 8192, merge_soon=True) == ("pc-c", "")
    assert pcrun.idle_pc([t, b], [], 11000)[0] == ""                         # 메모리가 안 들어간다
    assert pcrun.idle_pc([t, {**b, "crowded": True}], [], 8192)[0] == ""
    assert pcrun.idle_pc([t, b], [{"pc": "pc-b", "state": "running", "caller": "session"}], 8192)[0] == ""


class World:
    """콘솔·PC·로컬 대역. `answers[pc]` 는 submit 답 목록, `polls[pc]` 는 poll 답 목록, `seeds[pc]` 는 seed-has 답
    (`pcs.Reply`, 없으면 씨앗이 있다)."""
    def __init__(self, board, runs=()):
        self.board, self.runs, self.calls, self.ledger = board, list(runs), [], {}
        self.answers, self.polls, self.seeds, self.local_rc = {}, {}, {}, 0
        self.t, self.merge_soon, self.batch_wait, self.lid = 0.0, False, None, 1

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def api(self, action, form):
        self.calls.append(("api", action, dict(form)))
        if action == "list":
            return {"pcs": self.board, "runs": self.runs, "repo": "demo", "merge_soon": self.merge_soon,
                    **({} if self.batch_wait is None else {"batch_wait": self.batch_wait})}
        if action == "run-begin":
            self.ledger = {"id": self.lid}
            return {"id": self.lid, "repo": "demo"}
        self.ledger.update({k: v for k, v in form.items() if k != "id"})
        return {"ok": True}

    def ssh(self, target, words, input=None, raw=False):
        pc = target.split("@")[1].split(".")[0]
        self.calls.append(("ssh", pc, words[0]))
        if raw:
            return 0, b"line\n" if words[0] == "log" and words[-1] == "0" else b"", ""
        if words[0] == "sync-has":
            return pcs.Reply("ok", {"ok": True, "same": True}, "")
        if words[0] == "seed-has":
            return self.seeds.get(pc) or pcs.Reply("ok", {"ok": True, "has": True}, "")
        if words[0] == "submit":
            got = self.answers.get(pc, [{"ok": True, "state": "running"}]).pop(0)
            return pcs.Reply("ok" if got.get("ok") else "agent", got, "")
        if words[0] == "poll":
            return pcs.Reply("ok", {"ok": True, **self.polls.get(pc, [{"state": "done", "rc": 0}]).pop(0)}, "")
        if words[0] == "cancel":
            return pcs.Reply("ok", {"ok": True, "state": "running"}, "")
        raise AssertionError(words)

    def local(self, argv, cwd, env, *, low_prio):
        self.calls.append(("local", tuple(argv), low_prio))
        return self.local_rc

@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "r"
    (r / ".watchdog").mkdir(parents=True)
    (r / ".watchdog" / "repo.toml").write_text(
        'schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'
        '[pcrun.kinds.claude-test]\ncmd = ["bin/claude-test", "--here"]\nmem_mb = 1024\n')
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    monkeypatch.setattr(pcsnap, "make", lambda wt: {"sha": SHA, "tree": "b" * 40, "fallback": None, "clean": True,
                                                    "untracked": [], "warnings": []})
    monkeypatch.setattr(pcsnap, "push", lambda *a, **k: (True, ""))
    monkeypatch.setattr(config, "PCRUN_SLOT_DIR", str(tmp_path / "slots"))
    return r

def _go(w, repo, priority="session", deadline=None, pick="", site=lambda k, d=None: d, ref="", env=None, **opts):
    out = io.BytesIO()
    o = pcrun.Opts(kind="claude-test", priority=priority, deadline=deadline, pick=pick, label="t", ref=ref, **opts)
    rc = pcrun.run(o, cwd=str(repo), env=env or {}, api=w.api, ssh=w.ssh, local=w.local, out=out, clock=w.clock,
                   sleep=w.sleep, site=site)
    return rc, out.getvalue().decode()

def test_picked_pc_that_does_not_take_says_why_once_and_goes_on(repo):
    w = World([_pc("pc-b", rank=1), _pc("pc-c", rank=2, takes=False, codes=("agent",))])
    rc, out = _go(w, repo, "session", pick="pc-c")
    assert rc == 0 and out.count("PC-RUN 집은 PC pc-c — 지금 못 쓴다(agent 글) — 받는 자리로 간다") == 1
    assert [c[1] for c in w.calls if c[0] == "ssh" and c[2] == "submit"] == ["pc-b"]
    rc, out = _go(World([_pc("pc-b")]), repo, "session", pick="nope")
    assert rc == 0 and "PC-RUN 집은 PC nope — 지금 못 쓴다(등록된 PC 가 아니다)" in out
    rc, out = _go(World([_pc("pc-b")]), repo, "session", pick="pc-b")
    assert rc == 0 and "집은 PC" not in out

def test_merge_refused_goes_next_then_infra(repo):
    w = World([_pc("pc-b", rank=1), _pc("pc-c", rank=2)])
    w.answers = {"pc-b": [{"ok": False, "code": "closed", "reason": "닫힘"}],
                 "pc-c": [{"ok": False, "code": "busy", "reason": "자리"}]}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 69 and out.rstrip().splitlines()[-1].startswith("PC-RUN 인프라 실패 — PC 자리 없음")
    assert [c[1] for c in w.calls if c[0] == "ssh" and c[2] == "submit"] == ["pc-b", "pc-c"]
    notes = " · ".join(c[2]["note"] for c in w.calls if c[0] == "api" and c[1] == "run-update" and c[2].get("note"))
    assert w.ledger["state"] == "failed" and "pc-b closed" in notes and "pc-c busy" in notes

def test_green_remote_run_streams_and_passes_rc(repo):
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "running"}, {"state": "done", "rc": 1}]}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 1 and "line\n" in out and "PC-RUN 끝 — pc-b rc=1" in out
    upd = [c[2] for c in w.calls if c[0] == "api" and c[1] == "run-update"]
    assert {"pc": "pc-b", "state": "running"}.items() <= upd[0].items() and upd[-1]["state"] == "done"

def test_taken_out_mid_run_cancels_and_resends(repo):
    w = World([_pc("pc-b", rank=1), _pc("pc-c", rank=2)])
    w.polls = {"pc-b": [{"state": "running"}] * 10, "pc-c": [{"state": "done", "rc": 0}]}
    real = w.api

    def api(action, form):
        if action == "list" and w.t >= pcrun.BOARD_S:
            w.board = [_pc("pc-b", rank=1, takes=False, codes=("off",)), _pc("pc-c", rank=2)]
        return real(action, form)
    w.api = api
    rc, _out = _go(w, repo, "batch", deadline=3600)
    assert rc == 0
    seq = [(c[1], c[2]) for c in w.calls if c[0] == "ssh" and c[2] in ("submit", "cancel")]
    assert seq == [("pc-b", "submit"), ("pc-b", "cancel"), ("pc-c", "submit")]

def test_resend_after_relayed_output_prints_the_marker_once(repo):
    """앞 시도가 출력을 흘렸으면 다음 시도 앞에 표지 한 줄 — 워커는 그 뒤만 판정한다. 흘린 게 없으면 표지도 없다."""
    w = World([_pc("pc-b", rank=1), _pc("pc-c", rank=2)])
    w.polls = {"pc-b": [{"state": "running"}] * 10, "pc-c": [{"state": "done", "rc": 0}]}
    real = w.api
    w.api = lambda a, f: (setattr(w, "board", [_pc("pc-b", takes=False, codes=("off",)), _pc("pc-c", rank=2)])
                          if a == "list" and w.t >= pcrun.BOARD_S else None) or real(a, f)
    rc, out = _go(w, repo, "merge", deadline=3600)
    assert rc == 0 and out.count(pcrun.RESEND_LINE + "\n") == 1
    first, rest = out.split(pcrun.RESEND_LINE + "\n")
    assert "line\n" in first and "PC-RUN pc-c 에서 돈다" in rest and rest.count("line\n") == 1
    assert pcrun.last_attempt(out) == rest

    w = World([_pc("pc-b", rank=1), _pc("pc-c", rank=2)])
    w.answers = {"pc-b": [{"ok": False, "code": "closed", "reason": "닫힘"}]}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 0 and pcrun.RESEND_LINE not in out, "거절된 시도는 흘린 출력이 없다"


def test_tower_fallback_after_relayed_output_prints_the_marker(repo):
    w = World([_pc("pc-b", rank=1), _pc("t", ssh="local", rank=2)])
    w.polls = {"pc-b": [{"state": "lost", "end_reason": "oom"}]}
    rc, out = _go(w, repo, "batch", deadline=3600)
    assert rc == 0 and ("local", ("bin/claude-test", "--here"), True) in w.calls
    assert out.index("line\n") < out.index(pcrun.RESEND_LINE) < out.index("PC-RUN t 에서 돈다")


def test_busy_pc_is_not_cancelled(repo):
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "running"}] * 4 + [{"state": "done", "rc": 0}]}
    real = w.api
    w.api = lambda a, f: (setattr(w, "board", [_pc("pc-b", takes=False, codes=("busy",))]) if w.t > 0 else None) or real(a, f)
    assert _go(w, repo, "batch", deadline=3600)[0] == 0
    assert not [c for c in w.calls if c[0] == "ssh" and c[2] == "cancel"]

def test_session_waits_sixty_seconds_then_runs_here(repo):
    w = World([_pc("pc-b", slots=1)])                         # 자리 1 = 머지 몫만 — 세션은 못 들어간다
    w.local_rc = 1
    rc, out = _go(w, repo, "session")
    assert rc == 1 and "PC-RUN 여기서 돈다" in out and w.t >= pcrun.SESSION_WAIT_S
    assert [c for c in w.calls if c[0] == "local"] == [("local", ("bin/claude-test", "--here"), False)]

def test_a_pc_without_seats_is_not_waited_for(repo):
    """자리가 0 인 PC(세션만 받는 작업자, 관제소 자신)는 영영 안 빈다. 자리가 다 찬 PC 와 자리 칸이 없는 행은 기다린다."""
    w = World([_pc("t", ssh="local", rank=1, slots=0), _pc("pc-b", rank=2, slots=0)])
    rc, out = _go(w, repo, "session")
    assert rc == 0 and "PC-RUN 여기서 돈다 — 받는 PC 가 없다" in out and w.t == 0

    unknown = {k: v for k, v in _pc("pc-c").items() if k != "slots"}
    full = [{"id": i, "pc": "pc-b", "state": "running", "caller": "session"} for i in (1, 2)]
    for board, runs in (([_pc("pc-b")], full), ([unknown], [])):
        w = World([_pc("t", ssh="local", rank=1, slots=0), *board], runs)
        _go(w, repo, "session")
        assert w.t >= pcrun.SESSION_WAIT_S


def test_tower_candidate_runs_locally_on_a_slot(repo):
    w = World([_pc("tower", ssh="local", slots=3, rank=1), _pc("pc-b", rank=2)])
    assert _go(w, repo, "batch", deadline=600)[0] == 0
    assert [c for c in w.calls if c[0] == "local"] == [("local", ("bin/claude-test", "--here"), True)]
    assert not [c for c in w.calls if c[0] == "ssh"]

def test_crowded_tower_sends_away_unless_a_merge_is_coming(repo):
    board = [{**_pc("t", ssh="local", rank=1, slots=4), "crowded": True}, _pc("pc-b", rank=2)]
    w = World(board)
    rc, out = _go(w, repo, "batch")
    assert rc == 0 and w.ledger["pc"] == "pc-b" and not [c for c in w.calls if c[0] == "local"]
    w = World(board)
    w.answers["pc-b"] = [{"ok": False, "code": "memory"}]                    # 거절되면 바쁜 타워로 물러난다
    rc, out = _go(w, repo, "batch")
    assert rc == 0 and w.ledger["pc"] == "t"
    w = World(board)
    w.merge_soon = True
    rc, out = _go(w, repo, "batch")
    assert rc == 0 and w.ledger["pc"] == "t" and not [c for c in w.calls if c[0] == "ssh"]


def test_overloaded_tower_still_keeps_the_pc_for_a_coming_merge(repo):
    """타워가 과부하라 후보가 아니어도, `--pc` 로 집어도 머지 몫 PC 로는 안 간다 — 배치는 타워 자리, 세션은 60초 뒤 여기서."""
    board = [_pc("t", ssh="local", rank=1, slots=4, takes=False, codes=("busy",)), _pc("pc-b", rank=2)]
    for priority, pc, waited in (("batch", "t", 0), ("session", "", pcrun.SESSION_WAIT_S)):
        w = World(board)
        w.merge_soon = True
        rc, out = _go(w, repo, priority, pick="pc-b", deadline=600)
        assert rc == 0 and w.ledger["pc"] == pc and w.t >= waited and not [c for c in w.calls if c[0] == "ssh"]
        assert out.count("PC-RUN 집은 PC pc-b — 지금 못 쓴다(머지 게이트 몫으로 비워 둔다)") == 1
        assert waited == 0 or "PC-RUN 여기서 돈다 — 머지 게이트 몫으로 비워 둔다" in out


def _merge_asks(w, at, name="pc-b"):
    """`at` 초부터 원장에 그 PC 를 기다리는 머지 행이 선다."""
    real = w.api

    def api(action, form):
        if action == "list" and w.t >= at:
            w.runs, w.merge_soon = [{"id": 9, "pc": name, "state": "queued", "caller": "merge"}], True
        return real(action, form)
    w.api = api


@pytest.mark.parametrize("priority", ["session", "batch"])
def test_full_test_makes_room_for_a_waiting_merge(repo, priority):
    w = World([{**_pc("t", ssh="local", rank=1, slots=4), "crowded": True}, _pc("pc-b", rank=2)])
    w.polls = {"pc-b": [{"state": "running"}] * 10}
    _merge_asks(w, pcrun.BOARD_S)
    rc, out = _go(w, repo, priority, deadline=3600)
    assert rc == 0 and w.t <= pcrun.BOARD_S + pcrun.POLL_S
    assert [c[2] for c in w.calls if c[0] == "ssh" and c[2] in ("submit", "cancel")] == ["submit", "cancel"]
    assert [c for c in w.calls if c[0] == "local"] and w.ledger["pc"] == "t"
    assert "PC-RUN pc-b 를 머지 게이트에 비켜 준다" in out and pcrun.RESEND_LINE in out
    freed = [c[2] for c in w.calls if c[0] == "api" and c[1] == "run-update" and c[2].get("state") == "queued"]
    assert [f["pc"] for f in freed] == [""]                                  # 원장에서도 바로 그 PC 를 놓는다


def test_only_runs_that_can_use_the_tower_make_room(repo):
    toml = repo / ".watchdog" / "repo.toml"
    toml.write_text(toml.read_text() + "tower = false\n")
    for priority in ("session", "merge"):
        w = World([_pc("pc-b")])
        w.polls = {"pc-b": [{"state": "running"}] * 5 + [{"state": "done", "rc": 0}]}
        _merge_asks(w, pcrun.BOARD_S)
        assert _go(w, repo, priority, deadline=3600)[0] == 0
        assert not [c for c in w.calls if c[0] == "ssh" and c[2] == "cancel"]


MEM = {"ok": False, "code": "memory", "reason": "쓸 수 있는 메모리가 900 MB 다"}


def _yielder(pc="pc-b", yields=True):
    return {"id": 7, "pc": pc, "state": "running", "caller": "session", "yields": yields}


def test_merge_refused_for_memory_waits_for_the_yielding_run(repo):
    w = World([_pc("pc-b")], runs=[_yielder()])
    w.answers = {"pc-b": [MEM, MEM, {"ok": True, "state": "running"}]}       # 내려가는 중이라 한 번 더 거절된다
    real = w.api
    w.api = lambda a, f: (setattr(w, "runs", []) if w.t >= 30 else None) or real(a, f)
    rc, out = _go(w, repo, "merge", deadline=1800)
    assert rc == 0 and 30 <= w.t < pcrun.YIELD_WAIT_S and w.ledger["pc"] == "pc-b"
    upd = [c[2] for c in w.calls if c[0] == "api" and c[1] == "run-update"]
    assert {u["pc"] for u in upd if "pc" in u} == {"pc-b"} and "state" not in next(u for u in upd if "pc" in u)
    assert [u.get("note") for u in upd].count("pc-b memory") == 1
    assert out.count("비켜 주기를 기다린다") == 1


def test_merge_gives_up_after_the_wait_and_lets_go_of_the_pc(repo):
    w = World([_pc("pc-b")], runs=[_yielder()])
    w.answers = {"pc-b": [MEM]}
    rc, out = _go(w, repo, "merge", deadline=1800)
    assert rc == 69 and pcrun.YIELD_WAIT_S <= w.t <= pcrun.YIELD_WAIT_S + pcrun.POLL_S
    assert w.ledger["state"] == "failed" and w.ledger["pc"] == "" and "pc-b memory" in out
    beats = [c for c in w.calls if c[0] == "api" and c[1] == "run-update"]
    assert len(beats) >= w.t // pcrun.POLL_S                                 # 기다리는 동안 원장에서 안 사라진다


def test_merge_marks_the_wait_again_after_a_lost_write(repo):
    """기다린다는 표시가 콘솔 재시작에 사라져도 다음 회차가 다시 적는다. 원장 행을 못 열었으면 기다리지 않는다."""
    w = World([_pc("pc-b")], runs=[_yielder()])
    w.answers = {"pc-b": [MEM, {"ok": True, "state": "running"}]}
    real, marks = w.api, []

    def api(action, form):
        if action == "run-update" and form.get("pc") == "pc-b" and "state" not in form:
            marks.append(w.t)
            if len(marks) == 1:
                raise pcrun.ApiDown("다시 뜨는 중")
            w.runs = []
        return real(action, form)
    w.api = api
    assert _go(w, repo, "merge", deadline=1800)[0] == 0 and marks == [0, pcrun.POLL_S] and w.t <= 3 * pcrun.POLL_S
    w = World([_pc("pc-b")], runs=[_yielder()])
    w.answers = {"pc-b": [MEM]}
    real2 = w.api
    w.api = lambda a, f: {} if a == "run-begin" else real2(a, f)
    assert _go(w, repo, "merge", deadline=1800)[0] == 69 and w.t == 0


def test_gate_wait_leaves_room_for_one_run(repo):
    """PC 에서 돌다 비켜 온 배치는 마감이 얼마 안 남는다 — 게이트를 기다리느라 돌 몫을 쓰지 않는다."""
    with pcrun.gate_mark():
        for deadline, waited in ((pcrun.RUN_SHARE_S + 300, 300), (pcrun.RUN_SHARE_S - 100, 0)):
            w = World([_pc("t", ssh="local", slots=4)])
            assert _go(w, repo, "batch", deadline=deadline)[0] == 0 and waited <= w.t <= waited + pcrun.POLL_S


def test_merge_does_not_wait_when_nothing_yields_or_another_pc_takes_it(repo):
    w = World([_pc("pc-b")], runs=[_yielder(yields=False)])
    w.answers = {"pc-b": [MEM]}
    assert _go(w, repo, "merge", deadline=1800)[0] == 69 and w.t == 0
    w = World([_pc("pc-b", rank=1), _pc("pc-c", rank=2)], runs=[_yielder()])
    w.answers = {"pc-b": [MEM]}
    rc, out = _go(w, repo, "merge", deadline=1800)
    assert rc == 0 and w.ledger["pc"] == "pc-c" and "비켜 주기" not in out


def test_batch_keeps_off_the_tower_while_a_gate_full_test_runs(repo):
    """게이트 전체 시험과 main 점검이 타워에서 겹쳐 둘 다 시한에 걸렸다(12-18 머지 3030) — 배치는 다른 PC 로 가거나 기다린다."""
    t, b = _pc("t", ssh="local", rank=1, slots=4), _pc("pc-b", rank=2)
    with pcrun.gate_mark():
        w = World([t, b])
        assert _go(w, repo, "batch", deadline=3000)[0] == 0 and w.ledger["pc"] == "pc-b"
        w = World([t, b])
        assert _go(w, repo, "session")[0] == 0 and w.ledger["pc"] == "t"     # 세션은 그대로
        w = World([t, b])
        w.merge_soon = True
        rc, out = _go(w, repo, "batch", deadline=3000)
        assert rc == 0 and w.ledger["pc"] == "t" and w.t >= pcrun.GATE_WAIT_S and "게이트 전체 시험이 끝나기를" in out
    w = World([t, b])
    assert _go(w, repo, "batch", deadline=3000)[0] == 0 and w.ledger["pc"] == "t" and w.t == 0


def test_batch_goes_on_as_soon_as_the_gate_ends(repo):
    w = World([_pc("t", ssh="local", slots=4)])
    mark = pcrun.gate_mark()
    mark.__enter__()
    sleep = w.sleep
    w.sleep = lambda s: (sleep(s), mark.__exit__(None, None, None) if w.t == 30 else None)
    assert _go(w, repo, "batch", deadline=3000)[0] == 0 and 30 <= w.t < 60


def test_console_unreachable_per_caller(repo):
    w = World([])

    def down(action, form):
        raise pcrun.ApiDown("콘솔에 못 닿음")
    w.api = down
    assert _go(w, repo, "merge", deadline=600)[0] == 69
    rc, out = _go(w, repo, "session")
    assert rc == 0 and "PC-RUN 여기서 돈다" in out
    assert _go(w, repo, "batch", deadline=600)[0] == 0                       # 타워 자리(기본 2)에서 돈다

def test_missing_sync_keeps_it_on_the_tower(repo):
    toml = repo / ".watchdog" / "repo.toml"
    toml.write_text(toml.read_text() + 'sync = ["personal_plugins"]\n')
    w = World([_pc("pc-b")])
    rc, out = _go(w, repo, "session")
    assert "personal_plugins" in out and not [c for c in w.calls if c[0] == "ssh" and c[2] == "submit"]


# ── 판 3 사전 점검 판정(controller rulings)으로 더한 것 ─────────────────────────

def _git(cwd, *a):
    subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-c", "user.email=t@t",
                    "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True)

def _submits(w):
    """submit 요청 사전들 — `w.ssh` 를 감싸 base64url JSON 을 푼다."""
    sent, real = [], w.ssh

    def ssh(target, words, input=None, raw=False):
        if words[0] == "submit":
            sent.append(json.loads(base64.urlsafe_b64decode(words[1] + "=" * (-len(words[1]) % 4))))
        return real(target, words, input=input, raw=raw)
    w.ssh = ssh
    return sent

def test_worktree_sends_the_main_checkout_as_root(repo, tmp_path, monkeypatch):
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "c")
    wt = tmp_path / "wt"
    _git(repo, "worktree", "add", "-q", "-b", "side", str(wt))
    seen = []
    monkeypatch.setattr(pcsnap, "make", lambda w: seen.append(w) or {
        "sha": SHA, "tree": "b" * 40, "fallback": None, "clean": True, "untracked": [], "warnings": []})
    w = World([_pc("pc-b")])
    sent = _submits(w)
    assert _go(w, wt, "batch", deadline=600)[0] == 0
    roots = [c[2]["root"] for c in w.calls if c[0] == "api" and c[1] in ("list", "run-begin")]
    assert roots and {os.path.realpath(r) for r in roots} == {os.path.realpath(repo)}
    assert [os.path.realpath(s) for s in seen] == [os.path.realpath(wt)]          # 스냅숏은 부른 워크트리에서
    assert sent[0]["repo"] == "demo" and sent[0]["deadline_s"] == 600 and sent[0]["priority"] == "batch"
    assert sent[0]["pc_name"] == "pc-b"                          # 등록 이름 — PC 가 유닛 환경 `WATCHDOG_PCRUN_PC_NAME` 으로 건다

def test_site_env_is_resolved_or_keeps_it_off_the_pcs(repo):
    toml = repo / ".watchdog" / "repo.toml"
    toml.write_text(toml.read_text() + 'env = { WD_NAMES = "site:names" }\n')
    w = World([_pc("pc-b")])
    sent = _submits(w)
    rc, out = _go(w, repo, "session")
    assert rc == 0 and "names" in out and "PC-RUN 여기서 돈다" in out and not sent and w.t == 0
    w = World([_pc("pc-b")])
    sent = _submits(w)
    site = lambda k, d=None: {"names": "acme,demo"} if k == "pcrun.env" else d
    assert _go(w, repo, "session", site=site)[0] == 0
    assert sent[0]["env"] == {"WD_NAMES": "acme,demo"} and sent[0]["deadline_s"] == 7200

def _env_site(table):
    return lambda k, d=None: table if k == "pcrun.env" else d

def _env_toml(repo, extra=""):
    toml = repo / ".watchdog" / "repo.toml"
    toml.write_text(toml.read_text() + 'env = { WD_NAMES = "site:names", WD_HOME = "site:home" }\n' + extra)

def test_a_pc_table_overrides_only_its_own_values(repo):
    _env_toml(repo)
    site = _env_site({"names": "base", "home": "/h", "pc-b": {"names": "own"}})
    for pc, want in (("pc-b", "own"), ("pc-c", "base")):
        w = World([_pc(pc)])
        sent = _submits(w)
        assert _go(w, repo, "session", site=site)[0] == 0
        assert sent[0]["env"] == {"WD_NAMES": want, "WD_HOME": "/h"}

@pytest.mark.parametrize("priority", ["merge", "batch", "session"])
@pytest.mark.parametrize("table", [{"home": "/h", "pc-c": {"names": "own"}},                            # 한 대에만 있는 값
                                   {"home": "/h", "names": "own", "pc-b": {"names": ""}}])                 # 앞 PC 가 비운 값
def test_a_pc_without_the_value_is_skipped_for_the_next(repo, priority, table):
    _env_toml(repo)
    site = _env_site(table)
    w = World([_pc("pc-b"), _pc("pc-c", rank=2)])
    sent = _submits(w)
    rc, out = _go(w, repo, priority, site=site)
    assert rc == 0 and [(s["pc_name"], s["env"]["WD_NAMES"]) for s in sent] == [("pc-c", "own")]
    assert not [c for c in w.calls if c[0] == "ssh" and c[1] == "pc-b"]      # 값이 없는 PC 는 부르지도 않는다
    assert "PC-RUN pc-b 에는 안 보낸다 — 사이트 설정 [pcrun.env.pc-b] 에 쓸 값이 없다: names" in out

def test_an_emptied_value_keeps_the_kind_off_that_pc(repo):
    _env_toml(repo)
    site = _env_site({"names": "base", "home": "/h", "pc-b": {"home": ""}})
    w = World([_pc("pc-b")])
    sent = _submits(w)
    rc, out = _go(w, repo, "merge", site=site)
    assert rc == 69 and not sent and "PC 자리 없음" in out and "pc-b 에는 안 보낸다" in out and "쓸 값이 없다: home" in out

def test_sync_present_is_checked_and_a_vanished_path_skips_the_pc(repo, tmp_path):
    toml = repo / ".watchdog" / "repo.toml"
    toml.write_text(toml.read_text() + 'sync = ["names"]\nenv = { WD_NAMES = "sync:names" }\n')
    src = tmp_path / "names.txt"
    src.write_text("acme\n")
    site = lambda k, d=None: {"names": str(src)} if k == "pcrun.sync" else d
    w = World([_pc("pc-b")])
    sent = _submits(w)
    assert _go(w, repo, "batch", deadline=600, site=site)[0] == 0
    assert ("ssh", "pc-b", "sync-has") in w.calls and sent[0]["sync"] == ["names"]
    assert sent[0]["env"] == {"WD_NAMES": "sync:names"}                                   # PC 가 푼다
    src.unlink()
    w = World([_pc("pc-b")])
    rc, out = _go(w, repo, "merge", deadline=600, site=site)
    notes = " · ".join(c[2]["note"] for c in w.calls if c[0] == "api" and c[1] == "run-update" and c[2].get("note"))
    assert rc == 69 and not [c for c in w.calls if c[0] == "ssh"] and "pc-b sync names" in notes

def test_session_with_no_pc_that_takes_runs_here_at_once(repo):
    w = World([_pc("pc-b", takes=False, codes=("off",))])
    rc, out = _go(w, repo, "session")
    assert rc == 0 and "PC-RUN 여기서 돈다" in out and w.t == 0
    upd = [c[2] for c in w.calls if c[0] == "api" and c[1] == "run-update"]
    assert upd[0]["pc"] == "" and upd[0]["state"] == "running" and upd[-1] == {"id": "1", "state": "done", "rc": "0"}

def test_done_drains_the_log_before_the_end_line(repo):
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "done", "rc": 0}]}
    rc, out = _go(w, repo, "batch", deadline=600)
    assert rc == 0 and out.index("line\n") < out.index("PC-RUN 끝 — pc-b rc=0")

def _log_fails(w):
    """`log` 가 늘 ssh 실패(255)인 PC — 끝난 실행의 출력을 못 받는다."""
    real = w.ssh

    def ssh(target, words, input=None, raw=False):
        if raw and words[0] == "log":
            w.calls.append(("ssh", target.split("@")[1].split(".")[0], "log"))
            return 255, b"", "conn"
        return real(target, words, input=input, raw=raw)
    w.ssh = ssh


def test_merge_whose_final_drain_fails_is_infra_not_red(repo):
    """끝났는데 출력 끝을 못 받으면 마크가 빠진 rc 0 이 워커에 닿아 거짓 빨강이 된다 — 머지는 인프라(69)로 접는다."""
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "done", "rc": 0}]}
    _log_fails(w)
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 69, out
    last = out.rstrip().splitlines()[-1]
    assert last.startswith("PC-RUN 인프라 실패 — ") and "출력을 다 못 받았다" in last
    assert "PC-RUN 끝 — pc-b rc=0" in out
    logs = [c for c in w.calls if c[0] == "ssh" and c[2] == "log"]
    assert len(logs) == 1 + pcrun.DRAIN_TRIES and w.t >= pcrun.POLL_S + (pcrun.DRAIN_TRIES - 1) * pcrun.DRAIN_GAP_S


def test_other_callers_keep_the_rc_with_a_warning_when_the_final_drain_fails(repo):
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "done", "rc": 0}]}
    _log_fails(w)
    rc, out = _go(w, repo, "batch", deadline=600)
    assert rc == 0 and "인프라 실패" not in out
    assert "PC-RUN 경고 — pc-b 의 출력을 다 못 받았다" in out and out.rstrip().splitlines()[-1].startswith("PC-RUN 끝")


def test_drain_retries_wait_and_stop_at_the_first_success(repo):
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "done", "rc": 0}]}
    real, n = w.ssh, {"log": 0}

    def ssh(target, words, input=None, raw=False):
        if raw and words[0] == "log":
            n["log"] += 1
            if n["log"] in (2, 3):                       # 고리 안 한 번은 받고, 끝난 뒤 둘은 못 받다가 셋째에 받는다
                return 255, b"", "conn"
        return real(target, words, input=input, raw=raw)
    w.ssh = ssh
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 0 and n["log"] == 4 and "못 받았다" not in out


def test_deadline_cancels_once_and_is_infra(repo):
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "running"}] * 200}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 69 and out.rstrip().splitlines()[-1].startswith("PC-RUN 인프라 실패 — 마감")
    assert [c[2] for c in w.calls if c[0] == "ssh" and c[2] == "cancel"] == ["cancel"]
    assert w.ledger["state"] == "failed"

def test_merge_rc_outside_zero_to_two_is_infra(repo):
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "done", "rc": 127}]}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 69 and "PC-RUN 끝 — pc-b rc=127" in out and out.rstrip().endswith("(exit 69)")

def test_lost_and_unreachable_go_to_the_next_pc(repo):
    w = World([_pc("pc-b", rank=1), _pc("pc-c", rank=2), _pc("pc-d", rank=3)])
    w.polls = {"pc-b": [{"state": "lost", "end_reason": "oom"}]}
    real = w.ssh

    def ssh(target, words, input=None, raw=False):
        if "pc-c" in target and words[0] == "poll":
            w.calls.append(("ssh", "pc-c", "poll"))
            return pcs.Reply("conn", None, "Connection refused")
        return real(target, words, input=input, raw=raw)
    w.ssh = ssh
    rc, _out = _go(w, repo, "batch", deadline=3600)
    assert rc == 0 and [c[1] for c in w.calls if c[0] == "ssh" and c[2] == "submit"] == ["pc-b", "pc-c", "pc-d"]
    notes = " · ".join(c[2]["note"] for c in w.calls if c[0] == "api" and c[1] == "run-update" and c[2].get("note"))
    assert "pc-b lost" in notes and "pc-c 닿지 않음" in notes

def test_local_run_keeps_beating_and_ends_after_the_beats(repo, monkeypatch):
    monkeypatch.setattr(pcrun, "BOARD_S", 0.02)
    w = World([_pc("tower", ssh="local", slots=3)])
    lock = threading.Lock()
    real = w.api

    def api(action, form):
        with lock:
            return real(action, form)
    w.api = api
    w.local = lambda argv, cwd, env, *, low_prio: (threading.Event().wait(0.3), 0)[1]
    assert _go(w, repo, "batch", deadline=600)[0] == 0
    upd = [c[2] for c in w.calls if c[0] == "api" and c[1] == "run-update"]
    beats = [u for u in upd if set(u) == {"id"}]
    assert len(beats) >= 2 and upd[-1]["state"] == "done" and "state" not in upd[-2]

def test_batch_with_a_merge_only_tower_is_infra_not_a_wait(repo):
    w = World([_pc("tower", ssh="local", slots=1)])
    rc, out = _go(w, repo, "batch", deadline=600)
    assert rc == 69 and "타워에 배치 자리가 없다" in out and w.t == 0 and w.ledger["state"] == "failed"

def test_pcrun_off_marker_keeps_it_off_the_pcs(repo, monkeypatch, tmp_path):
    off = tmp_path / "off"
    off.write_text("")
    monkeypatch.setattr(config, "PCRUN_OFF", str(off))
    w = World([_pc("pc-b")])
    rc, out = _go(w, repo, "session")
    assert rc == 0 and "원격을 꺼 뒀다" in out and not [c for c in w.calls if c[0] == "ssh"]

def test_interrupt_while_waiting_cancels_the_remote_run(repo):
    w = World([_pc("pc-b")])
    real = w.ssh

    def ssh(target, words, input=None, raw=False):
        if words[0] == "poll":
            raise KeyboardInterrupt
        return real(target, words, input=input, raw=raw)
    w.ssh = ssh
    with pytest.raises(KeyboardInterrupt):
        _go(w, repo, "batch", deadline=600)
    assert [c[2] for c in w.calls if c[0] == "ssh"][-1] == "cancel"
    upd = [c[2] for c in w.calls if c[0] == "api" and c[1] == "run-update"]
    assert upd[-1] == {"id": "1", "state": "cancelled"} and w.ledger["state"] == "cancelled"

def test_interrupt_during_a_local_run_ends_cancelled_after_the_beats(repo, monkeypatch):
    monkeypatch.setattr(pcrun, "BOARD_S", 0.02)
    w = World([_pc("tower", ssh="local", slots=3)])
    lock = threading.Lock()
    real = w.api

    def api(action, form):
        with lock:
            return real(action, form)
    w.api = api

    def local(argv, cwd, env, *, low_prio):
        threading.Event().wait(0.1)
        raise KeyboardInterrupt
    w.local = local
    with pytest.raises(KeyboardInterrupt):
        _go(w, repo, "batch", deadline=600)
    upd = [c[2] for c in w.calls if c[0] == "api" and c[1] == "run-update"]
    assert len([u for u in upd if set(u) == {"id"}]) >= 1 and upd[-1] == {"id": "1", "state": "cancelled"}
    assert not [c for c in w.calls if c[0] == "ssh"]


# ── 씨앗(판 4) ──────────────────────────────────────────────────────────────

def test_pc_without_a_seed_is_dropped_before_any_push(repo, monkeypatch):
    """씨앗이 없는 PC 에는 push 하지 않는다 — 저장소 전체를 보내다 60초 시한을 넘긴다(판 4 실측). 다음 PC 로 간다."""
    pushed = []
    monkeypatch.setattr(pcsnap, "push", lambda *a, **k: pushed.append(a[1]) or (True, ""))
    w = World([_pc("pc-b", rank=1), _pc("pc-c", rank=2)])
    w.seeds = {"pc-b": pcs.Reply("ok", {"ok": True, "has": False}, "")}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 0 and pushed == ["user@pc-c.example"]
    assert f"PC-RUN pc-b 씨앗 없음 — {config.CLI_BIN}/pc seed pc-b" in out
    assert not [c for c in w.calls if c[0] == "ssh" and c[1] == "pc-b" and c[2] == "submit"]
    notes = " · ".join(c[2]["note"] for c in w.calls if c[0] == "api" and c[1] == "run-update" and c[2].get("note"))
    assert f"pc-b 씨앗 없음 — {config.CLI_BIN}/pc seed pc-b" in notes


def test_old_agent_that_does_not_know_seed_has_still_gets_the_push(repo, monkeypatch):
    """판 4 앞의 PC 쪽 사본은 `seed-has` 를 모르는 동사로 거절한다 — 묻지 못한 것이라 예전처럼 push 한다."""
    pushed = []
    monkeypatch.setattr(pcsnap, "push", lambda *a, **k: pushed.append(a[1]) or (True, ""))
    w = World([_pc("pc-b")])
    w.seeds = {"pc-b": pcs.Reply("agent", {"ok": False, "code": "bad-request", "reason": "모르는 동사: seed-has"}, "")}
    rc, _out = _go(w, repo, "merge", deadline=600)
    assert rc == 0 and pushed == ["user@pc-b.example"]


KEEP, RUN, GONE = "1" * 40, "2" * 40, "3" * 40


@pytest.mark.parametrize("data,local,pushed", [
    ({"ok": True, "has": True, "shas": [KEEP, RUN]}, {KEEP}, True),             # 씨앗 커밋이 이 머신에 있다
    ({"ok": True, "has": False, "shas": [RUN]}, {RUN}, True),                   # 실행 ref 만 — 그 push 가 씨앗을 만든다
    ({"ok": True, "has": True, "shas": [GONE]}, set(), False),                  # 이 머신에서 지워진 커밋뿐
    ({"ok": True, "has": False, "shas": []}, set(), False),                     # ref 가 없다
])
def test_seed_counts_only_commits_this_machine_has(repo, monkeypatch, data, local, pushed):
    """push 는 받는 쪽이 알린 ref 가운데 이 머신에 객체가 있는 것만 바탕으로 쓴다 — 씨앗이 있어도 그 커밋이 여기서
    지워졌으면 저장소 전체가 간다. 그래서 받은 커밋 가운데 여기 있는 것이 하나라도 있어야 보낸다."""
    asked, sent = [], []
    monkeypatch.setattr(pcsnap, "local_commits", lambda wt, shas: asked.append(list(shas)) or (set(shas) & local))
    monkeypatch.setattr(pcsnap, "push", lambda *a, **k: sent.append(a[1]) or (True, ""))
    w = World([_pc("pc-b")])
    w.seeds = {"pc-b": pcs.Reply("ok", data, "")}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert (rc == 0, bool(sent)) == (pushed, pushed)
    assert asked == ([data["shas"]] if data["shas"] else [])
    if not pushed:
        why = "씨앗 없음" if not data["shas"] else pcs.SEED_FOREIGN
        assert f"PC-RUN pc-b {why} — {config.CLI_BIN}/pc seed pc-b" in out


def test_other_agent_refusals_of_seed_has_drop_the_pc_with_its_reason(repo, monkeypatch):
    """낡은 사본의 `bad-request` 만 「예전처럼 push」 다 — 새 사본의 다른 거절은 그 까닭으로 버린다."""
    sent = []
    monkeypatch.setattr(pcsnap, "push", lambda *a, **k: sent.append(a[1]) or (True, ""))
    w = World([_pc("pc-b")])
    w.seeds = {"pc-b": pcs.Reply("agent", {"ok": False, "code": "error", "reason": "씨앗 ref 를 못 읽었다: bad"}, "")}
    rc, _out = _go(w, repo, "merge", deadline=600)
    notes = " · ".join(c[2]["note"] for c in w.calls if c[0] == "api" and c[1] == "run-update" and c[2].get("note"))
    assert rc == 69 and not sent and "pc-b 씨앗을 못 물었다 — error 씨앗 ref 를 못 읽었다: bad" in notes


def test_unreachable_seed_question_drops_the_pc(repo):
    w = World([_pc("pc-b")])
    w.seeds = {"pc-b": pcs.Reply("conn", None, "No route to host")}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 69 and "pc-b 닿지 않음" in out


def test_push_carries_the_worktree_head_and_a_keep_warning_does_not_stop_the_run(repo, monkeypatch):
    """스냅숏의 head 를 씨앗으로 함께 민다. 씨앗만 거절되면(push 는 성공·까닭 글) 경고 한 줄을 찍고 실행은 간다."""
    seen = []
    monkeypatch.setattr(pcsnap, "make", lambda wt: {"sha": SHA, "tree": "b" * 40, "head": "c" * 40, "fallback": None,
                                                    "clean": False, "untracked": [], "warnings": []})
    monkeypatch.setattr(pcsnap, "push", lambda *a, **k: seen.append(k.get("head")) or (True, "씨앗 ref 를 못 바꿨다 — 잠금"))
    rc, out = _go(World([_pc("pc-b")]), repo, "merge", deadline=600)
    assert rc == 0 and seen == ["c" * 40]
    assert "PC-RUN 경고 — pc-b 씨앗 ref 를 못 바꿨다 — 잠금" in out and "PC-RUN 끝 — pc-b rc=0" in out


def test_a_sync_name_missing_from_the_site_keeps_the_kind_on_this_machine(repo, tmp_path):
    """선언의 sync 에 `lib` 을 더했어도 사이트 설정 [pcrun.sync] 에 그 이름이 없으면 PC 로 안 간다 — 터지지 않고 「원격 안 감」
    한 줄 뒤 타워·부른 자리에서 돈다(판 4 — 사이트 쪽 `lib` 자리는 다른 저장소가 든다)."""
    toml = repo / ".watchdog" / "repo.toml"
    toml.write_text(toml.read_text() + 'sync = ["personal_plugins", "pubgate_names", "lib"]\n')
    have = {"personal_plugins": str(tmp_path), "pubgate_names": str(tmp_path / "n.txt")}
    site = lambda k, d=None: have if k == "pcrun.sync" else d
    w = World([_pc("pc-b")])
    rc, out = _go(w, repo, "session", site=site)
    assert rc == 0 and "PC-RUN 원격 안 감 — 사이트 설정 [pcrun.sync] 에 없다: lib" in out
    assert not [c for c in w.calls if c[0] == "ssh"] and [c for c in w.calls if c[0] == "local"]


def _tower_toml(repo, extra):
    (repo / ".watchdog" / "repo.toml").write_text(
        'schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'
        '[pcrun.kinds.claude-test]\ncmd = ["bin/claude-test", "--here"]\nmem_mb = 1024\n' + extra)

def test_tower_false_merge_with_no_pc_is_infra_not_a_tower_slot(repo):
    _tower_toml(repo, "tower = false\n")
    w = World([_pc("tower", ssh="local", slots=3, rank=1)])
    rc, out = _go(w, repo, "merge")
    assert rc == 69 and not [c for c in w.calls if c[0] == "local"] and w.ledger["state"] == "failed"

def test_tower_false_session_with_only_the_tower_runs_here_at_once(repo):
    _tower_toml(repo, "tower = false\n")
    w = World([_pc("tower", ssh="local", slots=3, rank=1)])
    rc, out = _go(w, repo, "session")
    assert rc == 0 and "PC-RUN 여기서 돈다" in out and w.t == 0
    assert [c for c in w.calls if c[0] == "local"] == [("local", ("bin/claude-test", "--here"), False)]
    assert w.ledger["pc"] == ""                                 # 타워 자리가 아니라 부른 자리

def test_tower_false_batch_with_only_the_tower_is_infra_for_the_caller(repo):
    _tower_toml(repo, "tower = false\n")
    w = World([_pc("tower", ssh="local", slots=3, rank=1)])
    rc, out = _go(w, repo, "batch", deadline=600)
    assert rc == 69 and not [c for c in w.calls if c[0] == "local"] and w.t == 0 and w.ledger["state"] == "failed"

def test_tower_false_batch_console_down_is_infra_not_a_tower_wait(repo):
    _tower_toml(repo, "tower = false\n")
    def down(action, form):
        raise pcrun.ApiDown("연결 거부")
    w = World([])
    w.api = down
    rc, out = _go(w, repo, "batch", deadline=600)
    assert rc == 69 and not [c for c in w.calls if c[0] == "local"]

def test_tower_false_still_picks_a_registered_pc(repo):
    _tower_toml(repo, "tower = false\n")
    w = World([_pc("tower", ssh="local", slots=3, rank=1), _pc("pc-b", rank=2)])
    assert _go(w, repo, "batch", deadline=600)[0] == 0
    assert [c for c in w.calls if c[0] == "ssh" and c[2] == "submit"] and not [c for c in w.calls if c[0] == "local"]

# ── 배치가 PC 자리를 기다린다(이슈 #20631) ──

def _busy_with(pc="pc-b", id=7, caller="session"):
    return {"id": id, "pc": pc, "state": "running", "caller": caller}

def _batch_world(repo, board=None, runs=None, wait=1800, extra=""):
    """타워를 못 쓰는 종류를 부르는 배치의 세계 — 기본은 받는 PC 한 대에 남의 시험이 돈다."""
    _tower_toml(repo, "tower = false\n" + extra)
    w = World([_pc("pc-b")] if board is None else board, [_busy_with()] if runs is None else runs)
    w.batch_wait = wait
    return w

def _when(w, change):
    """등록부를 읽을 때마다 `change()` 를 먼저 부른다 — 그 시각의 세계로 바꾼다."""
    real = w.api
    w.api = lambda a, f: (change() if a == "list" else None) or real(a, f)

def _updates(w):
    return [c[2] for c in w.calls if c[0] == "api" and c[1] == "run-update"]

def _sent(w):
    return [c[1] for c in w.calls if c[0] == "ssh" and c[2] == "submit"]

def test_batch_waits_and_takes_the_seat_when_it_frees(repo):
    w = _batch_world(repo)
    w.polls = {"pc-b": [{"state": "done", "rc": 1}]}
    _when(w, lambda: setattr(w, "runs", []) if w.t >= 2 * pcrun.POLL_S else None)
    rc, out = _go(w, repo, "batch", deadline=3600)
    assert rc == 1 and _sent(w) == ["pc-b"] and out.count("PC-RUN pc-b 자리를 기다린다 — 30분까지") == 1
    marks = [u for u in _updates(w) if u.get("state") == "queued"]
    assert len(marks) >= 2 and all(u["pc"] == "pc-b" for u in marks)      # 매번 다시 적는다
    assert not [u for u in _updates(w) if u.get("pc") == ""] and w.ledger["state"] == "done"

def test_batch_does_not_wait_for_a_pc_without_seats(repo):
    w = _batch_world(repo, board=[_pc("pc-b", slots=0)], runs=[])
    rc, out = _go(w, repo, "batch", deadline=5400)
    assert rc == 69 and w.t == 0 and "PC 자리 없음 — 받는 PC 가 없다" in out

def test_batch_wait_runs_out_is_69(repo):
    w = _batch_world(repo, wait=600)
    rc, out = _go(w, repo, "batch", deadline=5400)
    assert rc == 69 and 600 <= w.t <= 600 + pcrun.POLL_S and not _sent(w)
    assert "PC-RUN 인프라 실패 — PC 자리 없음 — 10분 기다렸다, 빈 자리가 없다" in out
    assert w.ledger["state"] == "failed" and w.ledger["pc"] == ""

@pytest.mark.parametrize("wait", [0, None])                               # 끔, 이 칸을 모르는 옛 콘솔
def test_batch_wait_zero_is_69_at_once(repo, wait):
    w = _batch_world(repo, wait=wait)
    rc, out = _go(w, repo, "batch", deadline=5400)
    assert rc == 69 and w.t == 0 and "기다" not in out and not [u for u in _updates(w) if u.get("pc")]

@pytest.mark.parametrize("why", ["down", "off", "unseen", "remote_off", "site"])
def test_batch_no_pc_can_take_is_69_at_once(repo, monkeypatch, tmp_path, why):
    w = _batch_world(repo, extra='env = { WD_HOME = "site:home" }\n' if why == "site" else "",
                     board=[_pc("pc-b", takes=why in ("remote_off", "site"), codes=() if why in ("remote_off", "site") else (why,))])
    if why == "remote_off":
        (tmp_path / "off").write_text("")
        monkeypatch.setattr(config, "PCRUN_OFF", str(tmp_path / "off"))
    site = _env_site({"home": "/h", "pc-b": {"home": ""}})
    rc, out = _go(w, repo, "batch", deadline=5400, site=site)
    assert rc == 69 and w.t == 0 and "자리를 기다린다" not in out and not _sent(w)

def test_batch_waits_for_the_pc_that_has_the_site_values(repo):
    """값이 없는 PC 는 자리가 나도 못 간다 — 차례가 앞이어도 그 이름으로 기다리지 않는다."""
    w = _batch_world(repo, extra='env = { WD_HOME = "site:home" }\n', board=[_pc("pc-b", rank=1), _pc("pc-c", rank=2)],
                     runs=[_busy_with("pc-b"), _busy_with("pc-c", 8)])
    _when(w, lambda: setattr(w, "runs", [_busy_with("pc-b")]) if w.t >= 30 else None)
    assert _go(w, repo, "batch", deadline=5400, site=_env_site({"home": "/h", "pc-b": {"home": ""}}))[0] == 0
    assert _sent(w) == ["pc-c"] and {u["pc"] for u in _updates(w) if u.get("state") == "queued"} == {"pc-c"}

def test_batch_marks_the_picked_pc_then_the_first_in_order(repo):
    for pick, want in (("pc-c", "pc-c"), ("", "pc-b")):
        w = _batch_world(repo, board=[_pc("pc-c", rank=2), _pc("pc-b", rank=1)], runs=[_busy_with("pc-b"), _busy_with("pc-c", 8)], wait=30)
        assert _go(w, repo, "batch", deadline=5400, pick=pick)[0] == 69
        assert {u["pc"] for u in _updates(w) if u.get("state") == "queued"} == {want}

@pytest.mark.parametrize("board,late", [([_pc("pc-b", takes=False, codes=("down",))], pcrun.DOWN_GRACE_S),
                                        ([_pc("pc-b", takes=False, codes=("busy", "off"))], 0), ([], 0)])
def test_batch_waiting_pc_goes_away_ends_early(repo, board, late):
    w = _batch_world(repo)
    _when(w, lambda: setattr(w, "board", board) if w.t >= 120 else None)
    rc, out = _go(w, repo, "batch", deadline=5400)
    assert rc == 69 and w.t == 120 + late and w.ledger["pc"] == "" and f"{(120 + late) // 60}분 기다렸다, 받는 PC 가 없다" in out

@pytest.mark.parametrize("code", ["unseen", "busy", "down"])
def test_batch_wait_rides_out_a_passing_state(repo, code):
    """콘솔이 막 다시 떠 아직 안 쟀거나 지금 도는 시험이 과부하를 냈다 — 기다리던 PC 가 없어진 것이 아니다."""
    w = _batch_world(repo)

    def change():
        w.board = [_pc("pc-b", takes=False, codes=(code,))] if 30 <= w.t < 90 else [_pc("pc-b")]
        w.runs = [_busy_with()] if w.t < 90 else []
    _when(w, change)
    assert _go(w, repo, "batch", deadline=5400)[0] == 0 and w.t >= 90 and _sent(w) == ["pc-b"]

def test_batch_starts_waiting_for_an_overloaded_pc(repo):
    """부른 때 이미 과부하다 — 도는 시험이 낸 부하라 기다린다. 붐비는 날 바로 접으면 기다림이 쓸모없다."""
    w = _batch_world(repo, board=[_pc("pc-b", takes=False, codes=("busy",))])

    def change():
        if w.t >= 300:
            w.board, w.runs = [_pc("pc-b")], []
    _when(w, change)
    rc, out = _go(w, repo, "batch", deadline=5400)
    assert rc == 0 and w.t >= 300 and _sent(w) == ["pc-b"], out

def test_batch_wait_survives_console_down(repo):
    w = _batch_world(repo)
    real = w.api

    def api(action, form):
        if 20 <= w.t < 200:
            raise pcrun.ApiDown("다시 뜨는 중")
        if w.t >= 260:
            w.runs = []
        return real(action, form)
    w.api = api
    assert _go(w, repo, "batch", deadline=5400)[0] == 0 and w.t >= 260 and _sent(w) == ["pc-b"]
    assert [u for u in _updates(w) if u.get("state") == "queued" and u["pc"] == "pc-b"]

def _over(**kw):
    return _pc("t", ssh="local", rank=1, slots=4, takes=False, codes=("busy",), **kw)

def _tower_world(board=None, runs=None, wait=1800):
    """타워에서도 도는 종류를 부르는 배치 — 타워는 과부하이고 다른 PC 에는 남의 시험이 돈다(이슈 #20687)."""
    w = World([_over(), _pc("pc-b", rank=2)] if board is None else board, [_busy_with()] if runs is None else runs)
    w.batch_wait = wait
    return w

def _here(w):
    return [c for c in w.calls if c[0] == "local"]

def test_overloaded_tower_batch_waits_for_a_pc_seat(repo):
    """12-24 04:30·07:30 — lg 가 차 있자 과부하인 타워로 바로 가 시한에 끊겼다. 기다린 시간은 마감에 세지 않는다."""
    w = _tower_world()
    sent = _submits(w)
    _when(w, lambda: setattr(w, "runs", []) if w.t >= 900 else None)
    rc, out = _go(w, repo, "batch", deadline=3000)
    assert rc == 0 and _sent(w) == ["pc-b"] and not _here(w) and out.count("PC-RUN pc-b 자리를 기다린다 — 20분까지") == 1
    assert 900 <= w.t < 1000 and [s["deadline_s"] for s in sent] == [3000]

def test_overloaded_tower_batch_waits_out_a_coming_merge(repo):
    """머지 몫으로 비워 둔 PC 는 머지가 끝날 때까지 안 간다(결정 20545.4) — 기다렸다가 간다."""
    w = _tower_world(runs=[])
    w.merge_soon = True
    _when(w, lambda: setattr(w, "merge_soon", w.t < 600))
    assert _go(w, repo, "batch", deadline=3000)[0] == 0 and _sent(w) == ["pc-b"] and 600 <= w.t < 700

def test_overloaded_tower_batch_goes_back_when_the_load_clears_or_the_wait_ends(repo):
    w = _tower_world()
    _when(w, lambda: setattr(w, "board", [_pc("t", ssh="local", rank=1, slots=4), _pc("pc-b", rank=2)]) if w.t >= 300 else None)
    assert _go(w, repo, "batch", deadline=3000)[0] == 0 and w.ledger["pc"] == "t" and 300 <= w.t < 400 and _here(w)
    w = _tower_world()
    rc, out = _go(w, repo, "batch", deadline=3000)
    assert rc == 0 and w.ledger["pc"] == "t" and pcrun.GATE_WAIT_S <= w.t <= pcrun.GATE_WAIT_S + pcrun.POLL_S and not _sent(w)

@pytest.mark.parametrize("wait,board", [(0, None), (1800, [_over()]), (1800, [_over(), _pc("pc-b", takes=False, codes=("off",))])])
def test_overloaded_tower_batch_does_not_wait_when_off_or_nobody_to_wait_for(repo, wait, board):
    w = _tower_world(board=board, wait=wait)
    assert _go(w, repo, "batch", deadline=3000)[0] == 0 and w.t == 0 and w.ledger["pc"] == "t"

def test_waiting_for_a_seat_does_not_use_up_the_wait_for_the_gate(repo):
    """자리를 다 기다린 뒤에도 타워 게이트와 겹치지 않는다(이슈 #20545) — 게이트를 기다리는 시간은 마감 안이라 보낸 명령의 시한을 안 넘긴다."""
    with pcrun.gate_mark():
        w = _tower_world()
        assert _go(w, repo, "batch", deadline=3000)[0] == 0 and w.ledger["pc"] == "t"
        assert 2 * pcrun.GATE_WAIT_S <= w.t <= 2 * pcrun.GATE_WAIT_S + 2 * pcrun.POLL_S

def test_batch_memory_refusal_waits_and_retries_after_run_ends(repo):
    w = _batch_world(repo, board=[_pc("pc-b", slots=4)])
    w.answers = {"pc-b": [MEM, {"ok": True, "state": "running"}]}
    _when(w, lambda: setattr(w, "runs", []) if w.t >= 30 else None)
    rc, out = _go(w, repo, "batch", deadline=5400)
    assert rc == 0 and w.t < pcrun.TIGHT_RETRY_S and _sent(w) == ["pc-b"] * 2 and w.ledger["pc"] == "pc-b"

def test_batch_refused_pc_is_tried_again_after_two_minutes_and_a_closed_one_is_not(repo):
    w = _batch_world(repo, runs=[])
    w.answers = {"pc-b": [{"ok": False, "code": "busy", "reason": "빈 자리가 없다"}, {"ok": False, "code": "closed", "reason": "닫힘"}]}
    rc, out = _go(w, repo, "batch", deadline=5400)
    assert rc == 69 and _sent(w) == ["pc-b"] * 2 and pcrun.TIGHT_RETRY_S <= w.t <= pcrun.TIGHT_RETRY_S + pcrun.POLL_S
    assert "2분 기다렸다, pc-b busy, pc-b closed" in out

def test_batch_wait_budget_is_one_for_the_whole_run(repo):
    w = _batch_world(repo, runs=[], wait=600)
    w.answers = {"pc-b": [MEM] * 20}
    rc, out = _go(w, repo, "batch", deadline=5400)
    assert rc == 69 and 600 <= w.t <= 600 + pcrun.POLL_S and out.count("자리를 기다린다") == 1

def test_wait_does_not_eat_deadline(repo):
    w = _batch_world(repo)
    sent = _submits(w)
    _when(w, lambda: setattr(w, "runs", []) if w.t >= 1000 else None)
    assert _go(w, repo, "batch", deadline=5400)[0] == 0 and w.t >= 1000
    assert [s["deadline_s"] for s in sent] == [5400]

def test_time_spent_marking_the_wait_does_not_eat_deadline(repo):
    """콘솔이 매달려 표지 한 번에 30초가 들어도 기다린 시간이다."""
    w = _batch_world(repo)
    sent, real = _submits(w), w.api

    def api(action, form):
        if form.get("state") == "queued":
            w.t += 30
        return real(action, form)
    w.api = api
    _when(w, lambda: setattr(w, "runs", []) if w.t >= 1000 else None)
    assert _go(w, repo, "batch", deadline=5400)[0] == 0 and w.t >= 1000
    assert [s["deadline_s"] for s in sent] == [5400]

def test_later_session_does_not_jump_waiting_batch(repo):
    row = {"id": 5, "pc": "pc-b", "state": "queued", "caller": "batch"}
    b = [_pc("pc-b", rank=1), _pc("pc-c", rank=2)]

    def names(priority, runs=(row,), **kw):
        return [p["name"] for p in pcrun.candidates(b, list(runs), priority, **kw)]
    assert names("session", lid=6) == names("batch", lid=6) == names("session") == ["pc-c"]
    assert names("session", [{**row, "caller": "session"}], lid=6) == ["pc-b", "pc-c"]      # 배치만 막는다
    assert names("session", [{**row, "pc": ""}], lid=6) == ["pc-b", "pc-c"]
    w = World(b, [row])
    w.lid = 6
    assert _go(w, repo, "session")[0] == 0 and _sent(w) == ["pc-c"]

def test_earlier_session_and_merge_are_not_blocked(repo):
    row = {"id": 5, "pc": "pc-b", "state": "queued", "caller": "batch"}
    b = [_pc("pc-b")]
    assert pcrun.candidates(b, [row], "session", lid=4) == b and pcrun.candidates(b, [row], "merge", lid=6) == b
    assert pcrun.candidates(b, [row], "merge") == b
    assert pcrun.reserved([_pc("pc-b"), _pc("pc-c")], [row]) == set()      # 머지 몫 셈도 머지 행만 본다

def test_a_waiting_batch_or_session_row_does_not_push_a_run_out(repo):
    """메모리로 거절된 머지의 표지와 같은 꼴이다 — 비켜 주는 것은 머지 행에만이다."""
    for caller in ("batch", "session"):
        w = World([_pc("pc-b")], [{"id": 9, "pc": "pc-b", "state": "queued", "caller": caller}])
        w.polls = {"pc-b": [{"state": "running"}] * 5 + [{"state": "done", "rc": 0}]}
        assert _go(w, repo, "session")[0] == 0 and not [c for c in w.calls if c[0] == "ssh" and c[2] == "cancel"]

def test_session_waiting_marks_the_pc_and_lets_go(repo):
    w = World([_pc("pc-b")], [_busy_with()])
    assert _go(w, repo, "session")[0] == 0
    marks = [(u.get("state"), u["pc"]) for u in _updates(w) if "pc" in u]
    assert marks[0] == ("queued", "pc-b") and marks[-2:] == [(None, ""), ("running", "")] and w.ledger["pc"] == ""

def test_tower_default_true_keeps_the_tower_slot(repo):
    _tower_toml(repo, "tower = true\n")
    w = World([_pc("tower", ssh="local", slots=3, rank=1)])
    assert _go(w, repo, "batch", deadline=600)[0] == 0
    assert [c for c in w.calls if c[0] == "local"] == [("local", ("bin/claude-test", "--here"), True)]

def test_here_lock_is_held_while_running_here_and_released_after(repo, tmp_path):
    _tower_toml(repo, 'here_lock = "esq-session"\n')
    w = World([_pc("pc-b", takes=False, codes=("off",))])
    seen = {}
    def local(argv, cwd, env, *, low_prio):
        f = open(os.path.join(config.PCRUN_SLOT_DIR, "here-esq-session.lock"), "a+")
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            seen["free"] = True
        except OSError:
            seen["free"] = False
        finally:
            f.close()
        return 0
    w.local = local
    rc, out = _go(w, repo, "session")
    assert rc == 0 and seen == {"free": False} and "자리를 기다린다" not in out
    f = open(os.path.join(config.PCRUN_SLOT_DIR, "here-esq-session.lock"), "a+")
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)               # 끝나면 풀려 있다
    f.close()

def test_here_lock_waits_for_the_holder_with_one_line(repo):
    _tower_toml(repo, 'here_lock = "esq-session"\n')
    w = World([_pc("pc-b", takes=False, codes=("off",))])
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    held = open(os.path.join(config.PCRUN_SLOT_DIR, "here-esq-session.lock"), "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    base_sleep = w.sleep
    def sleep(s):
        base_sleep(s)
        if w.t >= 3:
            held.close()                                         # 쥔 쪽이 끝났다
    w.sleep = sleep
    rc, out = _go(w, repo, "session")
    assert rc == 0 and out.count("PC-RUN 여기서 도는 자리를 기다린다") == 1 and w.t >= 3
    assert [c for c in w.calls if c[0] == "local"]

def test_here_lock_wait_honours_the_deadline(repo):
    _tower_toml(repo, 'here_lock = "esq-session"\n')
    w = World([_pc("pc-b", takes=False, codes=("off",))])
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    held = open(os.path.join(config.PCRUN_SLOT_DIR, "here-esq-session.lock"), "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        rc, out = _go(w, repo, "session", deadline=30)
    finally:
        held.close()
    assert rc == 69 and not [c for c in w.calls if c[0] == "local"]

def test_here_lock_wait_after_console_down_honours_the_deadline(repo):
    _tower_toml(repo, 'here_lock = "esq-session"\n')
    def down(action, form):
        raise pcrun.ApiDown("연결 거부")
    w = World([])
    w.api = down
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    held = open(os.path.join(config.PCRUN_SLOT_DIR, "here-esq-session.lock"), "a+")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        rc, out = _go(w, repo, "session", deadline=30)
    finally:
        held.close()
    assert rc == 69 and not [c for c in w.calls if c[0] == "local"]

def test_without_here_lock_no_lock_file_is_made(repo):
    w = World([_pc("pc-b", takes=False, codes=("off",))])
    assert _go(w, repo, "session")[0] == 0
    assert not any(n.startswith("here-") for n in os.listdir(config.PCRUN_SLOT_DIR)) if os.path.isdir(config.PCRUN_SLOT_DIR) else True


# ── 판 6 갈림길 2 — 커밋을 골라 보내는 `--ref` ──────────────────────────────────

def _committed(repo):
    """repo 에 커밋 하나를 만들고 작업본을 더럽힌다 → `(커밋 sha, 그 트리)`. `--ref` 는 작업본을 보지 않아야 한다."""
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "c")
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
    tree = subprocess.run(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, capture_output=True, text=True).stdout.strip()
    (repo / "dirty.txt").write_text("사람이 고치던 파일\n")
    return sha, tree

def test_ref_sends_that_commit_not_a_snapshot(repo, monkeypatch):
    sha, tree = _committed(repo)
    _git(repo, "commit", "-q", "--allow-empty", "-m", "뒤 커밋")         # HEAD 가 아닌 커밋도 보낸다
    monkeypatch.setattr(pcsnap, "make", lambda wt: (_ for _ in ()).throw(AssertionError("작업본 스냅숏")))
    pushed = []
    monkeypatch.setattr(pcsnap, "push", lambda *a, **k: pushed.append((a[4], k.get("head"))) or (True, ""))
    w = World([_pc("pc-b")])
    sent = _submits(w)
    rc, out = _go(w, repo, "batch", deadline=600, ref=sha[:10])
    assert rc == 0
    assert pushed == [(sha, sha)]                                     # 실행 ref 도 씨앗도 그 커밋(전체 sha)
    assert (sent[0]["sha"], sent[0]["tree"]) == (sha, tree)
    begin = next(c[2] for c in w.calls if c[0] == "api" and c[1] == "run-begin")
    assert begin["sha"] == sha                                        # 원장 sha 칸은 HEAD 가 아니라 그 커밋
    assert ("ssh", "pc-b", "seed-has") in w.calls                     # 씨앗 묻기는 그대로 거친다

@pytest.mark.parametrize("ref", ["xyz1234", "abc12", "A" * 40, "a" * 41, "abc1234 --all"])
@pytest.mark.parametrize("priority, rc", [("session", 2), ("batch", 2), ("merge", 69)])
def test_ref_with_a_bad_form_is_usage_before_any_pc(repo, ref, priority, rc):
    w = World([_pc("pc-b")])
    got, out = _go(w, repo, priority, deadline=600, ref=ref)
    assert got == rc and "사용법" in out and "--ref" in out and not w.calls

@pytest.mark.parametrize("priority, rc", [("session", 2), ("batch", 2), ("merge", 69)])
def test_ref_that_is_not_a_commit_here_is_usage_before_any_pc(repo, priority, rc):
    _committed(repo)
    w = World([_pc("pc-b")])
    got, out = _go(w, repo, priority, deadline=600, ref="0123456789abcdef0123456789abcdef01234567")
    assert got == rc and "사용법" in out and "커밋" in out and not w.calls

@pytest.mark.parametrize("priority, rc", [("session", 2), ("batch", 69), ("merge", 69)])
def test_ref_never_runs_on_the_tower_or_here(repo, priority, rc):
    sha, _tree = _committed(repo)
    w = World([_pc("tower", ssh="local", slots=3, rank=1)])
    got, out = _go(w, repo, priority, deadline=600, ref=sha)
    assert got == rc and not [c for c in w.calls if c[0] == "local"] and w.ledger["state"] == "failed"
    if priority == "session":
        assert "PC-RUN 사용법 — --ref" in out

@pytest.mark.parametrize("priority, rc", [("session", 2), ("batch", 69), ("merge", 69)])
def test_ref_with_the_console_down_is_not_run_here(repo, priority, rc):
    sha, _tree = _committed(repo)

    def down(action, form):
        raise pcrun.ApiDown("연결 거부")
    w = World([])
    w.api = down
    got, out = _go(w, repo, priority, deadline=600, ref=sha)
    assert got == rc and not [c for c in w.calls if c[0] == "local"]

def test_ref_batch_with_a_tower_kind_and_no_free_pc_is_infra_not_usage(repo):
    """tower=true 종류여도 `--ref` 배치는 늘 69 — 타워 자리를 못 쓰니 부하에 따라 2 가 되지 않는다."""
    sha, _tree = _committed(repo)
    _tower_toml(repo, "tower = true\n")
    w = World([_pc("tower", ssh="local", slots=3, rank=1), _pc("pc-b", rank=2, takes=False, codes=("agent",))])
    got, out = _go(w, repo, "batch", deadline=600, ref=sha)
    assert got == 69 and "PC 자리 없음" in out and not [c for c in w.calls if c[0] == "local"]
    assert w.ledger["state"] == "failed"

def test_ref_skips_the_tower_slot_for_a_pc(repo):
    sha, _tree = _committed(repo)
    w = World([_pc("tower", ssh="local", slots=3, rank=1), _pc("pc-b", rank=2)])
    assert _go(w, repo, "batch", deadline=600, ref=sha)[0] == 0
    assert [c[1] for c in w.calls if c[0] == "ssh" and c[2] == "submit"] == ["pc-b"]
    assert not [c for c in w.calls if c[0] == "local"]

def test_kinds_at_carries_results(tmp_path):
    (tmp_path / ".watchdog").mkdir()
    (tmp_path / ".watchdog" / "repo.toml").write_text(
        'schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'
        '[pcrun.kinds.a]\ncmd = ["bin/a"]\nmem_mb = 256\n[pcrun.kinds.b]\ncmd = ["bin/b"]\nmem_mb = 256\nresults = true\n')
    k = pcrun.kinds_at(str(tmp_path))
    assert k["a"]["results"] is False and k["b"]["results"] is True


def test_kinds_at_carries_here_cmd(tmp_path):
    (tmp_path / ".watchdog").mkdir()
    (tmp_path / ".watchdog" / "repo.toml").write_text(
        'schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'
        '[pcrun.kinds.a]\ncmd = ["bin/a"]\nmem_mb = 256\n[pcrun.kinds.b]\ncmd = ["bin/b"]\nmem_mb = 256\nhere_cmd = ["bin/h"]\n')
    k = pcrun.kinds_at(str(tmp_path))
    assert k["a"]["here_cmd"] == [] and k["b"]["here_cmd"] == ["bin/h"]


LIVE_TOML = ('schema = 1\n[repo]\nbase = "main"\n[gate]\ncmd = ["bin/t"]\n'
             '[pcrun.kinds.claude-test]\ncmd = ["bin/claude-test", "--here"]\nmem_mb = 1024\n'
             '[pcrun.kinds.live]\ncmd = ["tests/live/pc_live.py"]\nmem_mb = 1024\nresults = true\n')

def _bundle(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name); info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()

class LiveWorld(World):
    def __init__(self, board, bundle=b"", results_rc=0):
        super().__init__(board)
        self.bundle, self.results_rc = bundle, results_rc

    def ssh(self, target, words, input=None, raw=False, timeout=None):
        if raw and words[0] == "results":
            self.calls.append(("ssh", target.split("@")[1].split(".")[0], "results", timeout))
            return self.results_rc, self.bundle, "" if self.results_rc == 0 else "boom"
        return super().ssh(target, words, input=input, raw=raw)

def _live(w, repo, out=""):
    (repo / ".watchdog" / "repo.toml").write_text(LIVE_TOML)
    o = pcrun.Opts(kind="live", priority="session", label="t", out=out)
    buf = io.BytesIO()
    rc = pcrun.run(o, cwd=str(repo), env={}, api=w.api, ssh=w.ssh, local=w.local, out=buf, clock=w.clock, sleep=w.sleep,
                   site=lambda k, d=None: d)
    return rc, buf.getvalue().decode()

def _new(name, version=3):
    return {**_pc(name), "sample": {"version": version}}

def test_results_kind_needs_out_and_others_refuse_it(repo, tmp_path):
    rc, text = _live(LiveWorld([_new("pc-b")]), repo)
    assert rc == 2 and "--out <자리> 가 필요하다" in text
    o = pcrun.Opts(kind="claude-test", out=str(tmp_path / "o"))
    buf = io.BytesIO()
    assert pcrun.run(o, cwd=str(repo), env={}, api=World([]).api, ssh=None, local=None, out=buf) == 2
    assert "--out 을 뺀다" in buf.getvalue().decode()

def test_captures_come_back_into_out(repo, tmp_path):
    w = LiveWorld([_new("pc-b")], bundle=_bundle({"out/shots/a.png": b"png", "out/r.json": b"{}"}))
    rc, text = _live(w, repo, out=str(tmp_path / "o"))
    assert rc == 0 and (tmp_path / "o" / "shots" / "a.png").read_bytes() == b"png"
    assert "PC-RUN 캡처 2개 — " in text and ("ssh", "pc-b", "results", pcrun.RESULTS_TIMEOUT_S) in w.calls

def test_lost_captures_are_infra_with_the_rc_kept(repo, tmp_path):
    w = LiveWorld([_new("pc-b")], results_rc=1)
    w.polls = {"pc-b": [{"state": "done", "rc": 1}]}
    rc, text = _live(w, repo, out=str(tmp_path / "o"))
    assert rc == 69 and "PC-RUN 끝 — pc-b rc=1" in text
    assert text.rstrip().splitlines()[-1].startswith("PC-RUN 인프라 실패 — pc-b 의 캡처를 못 받았다 — rc=1")
    assert sum(1 for c in w.calls if c[2] == "results") == pcrun.DRAIN_TRIES

def test_unpack_results_refuses_escaping_members(tmp_path):
    with pytest.raises(pcrun.pcagent.Refusal):
        pcrun.unpack_results(_bundle({"out/../evil": b"x"}), str(tmp_path / "o"))
    assert not (tmp_path / "evil").exists() and not list((tmp_path / "o").iterdir())

@pytest.mark.parametrize("board, priority, deadline, said", [
    ([_pc("tower", ssh="local", slots=3, rank=1)], "batch", 600, "PC-RUN tower 에서 돈다"),              # 등록부 타워 행
    ([_pc("pc-b", takes=False, codes=("off",))], "batch", 600, "PC-RUN 타워 자리를 기다린다"),          # 타워 자리 기다림
    ([_pc("pc-b", takes=False, codes=("off",))], "session", None, "PC-RUN 여기서 돈다"),               # 부른 자리
])
def test_local_runs_carry_the_loop_marker_but_not_the_pc_marker(repo, board, priority, deadline, said):
    """타워에서 도는 길 셋은 되보내기 막이(`WATCHDOG_PCRUN_INSIDE`)만 붙인다 — PC 표지(`WATCHDOG_PCRUN_PC`)를 붙이면
    `bin/claude-test` 레인이 1800 을 받아 머지 게이트 예산 1200 을 넘긴다(이슈 #20228 판 4 최종 리뷰)."""
    seen = []
    w = World(board)
    w.local = lambda argv, cwd, env, *, low_prio: seen.append(env) or 0
    rc, out = _go(w, repo, priority, deadline=deadline)
    assert rc == 0 and said in out and len(seen) == 1
    assert seen[0]["WATCHDOG_PCRUN_INSIDE"] == "1" and "WATCHDOG_PCRUN_PC" not in seen[0]

def test_local_fallback_writes_straight_into_out(repo, tmp_path):
    seen = {}
    w = LiveWorld([])
    w.local = lambda argv, cwd, env, *, low_prio: seen.update(env) or 0
    rc, _ = _live(w, repo, out=str(tmp_path / "o"))
    assert rc == 0 and seen["WATCHDOG_PCRUN_OUT"] == str(tmp_path / "o") and (tmp_path / "o").is_dir()


@pytest.mark.parametrize("code", ["cap_day", "cap_hour"])
def test_over_the_traffic_cap_keeps_the_running_test_and_takes_no_new_one(repo, code):
    """트래픽 한도를 넘어도 도는 시험은 끝까지 둔다(이슈 #20768) — 새 고르기에서만 빠진다."""
    w = World([_pc("pc-b")])
    w.polls = {"pc-b": [{"state": "running"}] * 10 + [{"state": "done", "rc": 0}]}
    over = _pc("pc-b", takes=False, codes=(code,))
    real = w.api
    w.api = lambda a, f: (setattr(w, "board", [over]) if w.t > 0 else None) or real(a, f)
    assert _go(w, repo, "batch", deadline=3600)[0] == 0
    assert w.board == [over] and w.t >= pcrun.BOARD_S, "넘은 보드를 다시 읽은 뒤까지 돌았다"
    assert not [c for c in w.calls if c[0] == "ssh" and c[2] == "cancel"]
    assert [p["name"] for p in pcrun.candidates([over, _pc("pc-c", rank=2)], [], "batch")] == ["pc-c"]
