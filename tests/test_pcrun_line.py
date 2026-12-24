"""`bin/pc-run` 의 줄 고리(`pcrun`, 이슈 #20701) — 차례를 받은 PC 에서만 돌고, 거절·끊김·콘솔 재시작에도 자리를 지킨다."""
import base64, fcntl, json, os, threading
import pytest
import config, heavyline, pcrun, pcs
from test_pcrun import World, _go, _pc, repo  # noqa: F401 — repo 는 fixture

DOWN = pcrun.ApiDown("닿지 않는다")
GONE = pcrun.ApiDown("HTTP 404 그런 실행이 없다")
NO_PC = {"pc": "", "ahead": 0, "why": "받는 PC 가 없다"}


def turn(pc="", ahead=0, why=""):
    return {"pc": pc, "ahead": ahead, "why": why}


def far(name="pc-b", version=pcs.LINE_AGENT_MIN, **kw):
    return {**_pc(name, **kw), "sample": {"version": version}}


def tower(**kw):
    return _pc("t", ssh="local", slots=4, **kw)


class Line(World):
    """줄이 켜진 콘솔. `turns` 는 `run-turn` 답 목록(사전이나 `ApiDown`)이고 마지막 것은 되풀이한다. `down` 이 참이면 콘솔이 통째로 안 닿는다."""
    def __init__(self, board, turns=()):
        super().__init__(board)
        self.turns, self.on, self.down, self.reqs, self.lose = list(turns), True, False, [], 0

    def api(self, action, form):
        if self.down:
            self.calls.append(("down", action, dict(form)))
            raise DOWN
        if action == "run-turn":
            self.calls.append(("api", action, dict(form)))
            got = self.turns.pop(0) if len(self.turns) > 1 else self.turns[0]
            if isinstance(got, Exception):
                raise got
            return got
        if action == "run-update" and self.lose and form.get("state"):
            self.lose -= 1
            self.calls.append(("lost", action, dict(form)))
            raise DOWN
        got = super().api(action, form)
        return {**got, "line": self.on} if action == "list" else got

    def ssh(self, target, words, input=None, raw=False):
        if words[0] == "submit":
            self.reqs.append(json.loads(base64.urlsafe_b64decode(words[1] + "==")))
        return super().ssh(target, words, input=input, raw=raw)

    def local(self, argv, cwd, env, *, low_prio):
        self.locked = pcrun.heavy_slot(wait_s=0) is None      # 도는 동안 `heavy.lock` 을 쥐고 있나
        return super().local(argv, cwd, env, low_prio=low_prio)

    def forms(self, action):
        return [c[2] for c in self.calls if c[0] == "api" and c[1] == action]

    def ran(self):
        """실행이 시작된 자리들 — 로컬은 `t`, 원격은 submit 을 받은 PC."""
        return ["t" if c[0] == "local" else c[1] for c in self.calls if c[0] == "local" or c[0] == "ssh" and c[2] == "submit"]


def _locks_free():
    f = pcrun.heavy_slot(wait_s=0)
    assert f is not None
    f.close()


# ── 계약 1 — 기다린다 ───────────────────────────────────────────────────────

def test_waits_for_its_turn_then_runs_there(repo):
    w = Line([tower(), far()], [turn(ahead=2, why="앞 까닭")] * 50 + [turn(ahead=1, why="t 가 비면 시작한다")] * 50 + [turn("t")])
    rc, out = _go(w, repo, "session", deadline=600)
    assert rc == 0 and w.t >= 1000 and w.ran() == ["t"] and w.locked
    assert [ln for ln in out.splitlines() if "줄에서 기다린다" in ln] == [
        "PC-RUN 줄에서 기다린다 — 앞에 2개, 앞 까닭", "PC-RUN 줄에서 기다린다 — 앞에 1개, t 가 비면 시작한다"]
    assert [c for c in w.calls if c[0] == "local"] == [("local", ("bin/claude-test", "--here"), True)]
    assert w.ledger["state"] == "done" and w.ledger["pc"] == "t"
    _locks_free()


def test_only_the_time_in_line_is_free(repo):
    """줄에서 기다린 시간만 마감에서 뺀다 — PC 에서 돈 시간은 그대로 센다."""
    w = Line([far()], [turn(ahead=1, why="x")] * 100 + [turn("pc-b")])
    w.polls = {"pc-b": [{"state": "running"}] * 200}
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 69 and "마감 600초에 닿았다" in out and 1600 <= w.t < 1700
    assert 580 <= w.reqs[0]["deadline_s"] <= 600


# ── 계약 2 — 갈 수 있는 곳 ──────────────────────────────────────────────────

def _no_tower(repo):
    toml = repo / ".watchdog" / "repo.toml"
    toml.write_text(toml.read_text() + "tower = false\n")


def test_session_kind_without_tower_still_may_use_this_machine(repo):
    _no_tower(repo)
    for priority, want in (("session", "1"), ("batch", "0"), ("merge", "0")):
        w = Line([tower(), far()], [turn("pc-b")])
        assert _go(w, repo, priority)[0] == 0
        assert w.forms("run-turn")[0]["tower"] == want and w.forms("run-turn")[0]["remote"] == "1", priority


def test_ref_never_asks_for_the_tower(repo, monkeypatch):
    monkeypatch.setattr(pcrun._Run, "resolve_ref", lambda self: setattr(self, "snap", {"sha": "c" * 40, "tree": "d" * 40}) or "")
    for priority in ("session", "batch", "merge"):
        w = Line([tower(), far()], [turn("pc-b")])
        assert _go(w, repo, priority, ref="c" * 40)[0] == 0
        assert w.forms("run-turn")[0]["tower"] == "0" and w.reqs[0]["sha"] == "c" * 40


def test_old_agent_is_skipped(repo):
    w = Line([tower(), far("pc-b", version=pcs.LINE_AGENT_MIN - 1)], [turn("t")])
    assert _go(w, repo, "session")[0] == 0
    assert w.forms("run-turn")[0]["skip"] == "pc-b" and w.forms("run-turn")[0]["remote"] == "0"
    w = Line([tower(), far("pc-b", version=pcs.LINE_AGENT_MIN - 1), far("pc-c")], [turn("t")])
    assert _go(w, repo, "session")[0] == 0
    assert w.forms("run-turn")[0]["skip"] == "pc-b" and w.forms("run-turn")[0]["remote"] == "1"


def test_a_pc_hot_from_its_own_run_still_counts(repo):
    """과부하만으로 안 받는 PC 는 줄에서는 받는 것이다(`heavyline.open_pcs`) — 지금 도는 시험이 낸 부하다."""
    w = Line([far(takes=False, codes=("busy",))], [turn("pc-b")])
    assert _go(w, repo, "merge")[0] == 0 and w.forms("run-turn")[0]["remote"] == "1"
    w = Line([far(takes=False, codes=("off",)), tower()], [turn("t")])
    assert _go(w, repo, "session")[0] == 0 and w.forms("run-turn")[0]["remote"] == "0"


def test_pc_without_the_site_value_is_skipped(repo):
    toml = repo / ".watchdog" / "repo.toml"
    toml.write_text(toml.read_text() + 'env = { J = "site:jdk" }\n')
    site = lambda k, d=None: {"pcrun.env": {"pc-c": {"jdk": "/j"}}}.get(k, d)
    w = Line([far("pc-b"), far("pc-c"), tower()], [turn("pc-c")])
    assert _go(w, repo, "session", site=site)[0] == 0
    assert w.forms("run-turn")[0]["skip"] == "pc-b" and w.ran() == ["pc-c"]


def test_remote_off_asks_for_the_tower_only(repo, monkeypatch, tmp_path):
    (tmp_path / "off").write_text("")
    monkeypatch.setattr(config, "PCRUN_OFF", str(tmp_path / "off"))
    w = Line([tower(), far()], [turn("t")])
    assert _go(w, repo, "session")[0] == 0 and w.forms("run-turn")[0]["remote"] == "0"


# ── 계약 3·4 — 불린 자리에서 돈다, 안 되면 줄로 ─────────────────────────────

def test_remote_turn_submits_a_line_run(repo):
    w = Line([far(slots=3)], [turn("pc-b")])
    rc, out = _go(w, repo, "merge", deadline=600)
    assert rc == 0 and w.reqs[0]["line"] is True and w.reqs[0]["slots"] == 1 and "PC-RUN 끝 — pc-b rc=0" in out


@pytest.mark.parametrize("code", ["memory", "busy"])
def test_refused_pc_goes_back_to_the_line_and_is_skipped_for_a_while(repo, code):
    w = Line([far("pc-b"), tower()], [turn("pc-b")] + [turn(ahead=0, why="t 가 비면 시작한다")] * 20 + [turn("pc-b")])
    w.answers = {"pc-b": [{"ok": False, "code": code, "reason": "글"}, {"ok": True, "state": "running"}]}
    rc, _out = _go(w, repo, "session")
    assert rc == 0 and w.ran() == ["pc-b", "pc-b"]
    api = [c[1:] for c in w.calls if c[0] == "api"]
    back = api.index(("run-update", {"id": "1", "state": "queued", "pc": ""}))
    asks = [i for i, c in enumerate(api) if c[0] == "run-turn"]
    assert asks[0] < back < asks[1]                              # 되돌린 뒤에 다시 묻는다
    skips = [f["skip"] for f in w.forms("run-turn")]
    n = pcrun.TIGHT_RETRY_S // pcrun.POLL_S
    assert skips[0] == "" and skips[1:n + 1] == ["pc-b"] * n and set(skips[n + 1:]) == {""}
    assert len(w.forms("run-begin")) == 1


def test_other_refusals_stay_skipped(repo):
    w = Line([far("pc-b"), tower()], [turn("pc-b")] + [turn(why="x")] * 30 + [turn("t")])
    w.answers = {"pc-b": [{"ok": False, "code": "closed", "reason": "닫힘"}]}
    assert _go(w, repo, "session")[0] == 0 and w.ran() == ["pc-b", "t"]
    assert {f["skip"] for f in w.forms("run-turn")[1:]} == {"pc-b"}


def test_a_lost_return_is_sent_again_before_asking(repo):
    """줄로 되돌린다는 알림이 사라지면 행이 그 PC 를 쥔 채 남는다 — 닿을 때까지 다시 보내고 그 뒤에 묻는다."""
    w = Line([far("pc-b"), tower()], [turn("pc-b"), turn("t")])
    w.answers = {"pc-b": [{"ok": False, "code": "memory", "reason": "글"}]}
    w.lose = 2
    assert _go(w, repo, "session")[0] == 0 and w.ran() == ["pc-b", "t"]
    seq = [(c[0], c[1]) for c in w.calls if c[0] == "lost" or c[0] == "api" and (c[1] == "run-turn" or c[2].get("state") == "queued")]
    assert seq == [("api", "run-turn"), ("lost", "run-update"), ("lost", "run-update"), ("api", "run-update"), ("api", "run-turn")]


def test_old_style_run_on_the_tower_sends_it_back(repo):
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    old = open(pcrun.slot_path("heavy"), "a+")
    fcntl.flock(old, fcntl.LOCK_SH)
    w = Line([tower()], [turn("t")])
    sleep = w.sleep
    w.sleep = lambda s: (sleep(s), old.close() if w.t >= 100 else None)
    rc, out = _go(w, repo, "session", deadline=60)               # 그 기다림도 줄에서 기다린 시간이다
    assert rc == 0 and w.t >= 100 and w.ran() == ["t"] and w.locked
    backs = [f for f in w.forms("run-update") if f.get("state") == "queued"]
    assert len(backs) == 3 and all(f["pc"] == "" for f in backs)
    assert out.count("줄 밖에서 시작한 시험") == 1
    _locks_free()


def test_a_busy_tower_is_skipped_while_another_pc_is_open(repo):
    """원장에 없는 시험이 타워를 쥐고 있으면 다음 물음은 타워를 뺀다 — 안 빼면 빈 PC 를 두고 타워로만 되풀이해 불린다."""
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    with open(pcrun.slot_path("heavy"), "a+") as old:
        fcntl.flock(old, fcntl.LOCK_SH)
        w = Line([tower(), far()], [turn("t"), turn("pc-b")])
        assert _go(w, repo, "session")[0] == 0 and w.ran() == ["pc-b"]
    assert [f["skip"] for f in w.forms("run-turn")] == ["", "t"]


def test_a_busy_tower_keeps_its_place_while_the_other_pc_is_full(repo):
    """다른 PC 가 시험을 돌고 있으면 타워를 빼지 않는다 — 빼면 곧 빌 타워를 뒤의 것에 내준다."""
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    old = open(pcrun.slot_path("heavy"), "a+")
    fcntl.flock(old, fcntl.LOCK_SH)
    w = Line([tower(), far()], [turn("t")])
    w.runs = [{"id": 99, "pc": "pc-b", "caller": "batch", "state": "running"}]
    sleep = w.sleep
    w.sleep = lambda s: (sleep(s), old.close() if w.t >= 100 else None)
    assert _go(w, repo, "session")[0] == 0 and w.ran() == ["t"] and w.t < 140
    assert {f["skip"] for f in w.forms("run-turn")} == {""}


def test_an_unreachable_pc_comes_back_after_a_while(repo):
    """ssh 가 한 번 끊긴 PC 는 잠깐만 뺀다 — 오래 기다려 불린 `--ref` 배치가 그 한 번에 접히지 않게."""
    w = Line([far()], [turn("pc-b")])
    real, first = w.ssh, []

    def ssh(target, words, **kw):
        if words[0] == "submit" and not first:
            first.append(1)
            return pcs.Reply("conn", None, "끊겼다")
        return real(target, words, **kw)
    w.ssh = ssh
    ask = w.api
    w.api = lambda a, f: (ask(a, f), NO_PC)[1] if a == "run-turn" and f["skip"] else ask(a, f)
    assert _go(w, repo, "merge")[0] == 0 and w.t >= pcrun.TIGHT_RETRY_S and w.ran() == ["pc-b"]


def test_taken_out_mid_run_returns_to_the_line(repo):
    w = Line([far("pc-b"), tower()], [turn("pc-b"), turn("t")])
    w.polls = {"pc-b": [{"state": "running"}] * 10}
    real = w.api
    w.api = lambda a, f: (setattr(w, "board", [far("pc-b", takes=False, codes=("off",)), tower()]) if w.t >= 30 else None) or real(a, f)
    rc, out = _go(w, repo, "session")
    assert rc == 0 and w.ran() == ["pc-b", "t"] and ("ssh", "pc-b", "cancel") in w.calls and pcrun.RESEND_LINE in out
    assert len(w.forms("run-begin")) == 1 and w.forms("run-update")[-1]["state"] == "done"


def test_a_line_run_does_not_make_room_for_a_merge(repo):
    w = Line([far("pc-b"), tower()], [turn("pc-b")])
    w.runs = [{"id": 9, "pc": "pc-b", "state": "queued", "caller": "merge"}]
    w.polls = {"pc-b": [{"state": "running"}] * 8 + [{"state": "done", "rc": 0}]}
    assert _go(w, repo, "session")[0] == 0 and w.ran() == ["pc-b"] and ("ssh", "pc-b", "cancel") not in w.calls


def test_slow_remote_start_keeps_its_call(repo, monkeypatch):
    """소스를 싣느라 `CALL_S` 를 넘기는 실행 — 그 전에 원장을 `running` 으로 적어 부름을 지키고, 그동안 소식이 안 끊긴다."""
    monkeypatch.setattr(pcrun, "BOARD_S", 0.01)
    w = Line([far()], [turn("pc-b")])
    ticks = threading.Event()
    real = w.api

    def api(action, form):
        got = real(action, form)
        if action == "run-update":
            ticks.set()
        return got
    w.api = api
    seen = []

    def push(*a, **k):
        for t in (30, heavyline.CALL_S - 30):
            w.t = t
            ticks.clear(), ticks.wait(5), ticks.clear(), ticks.wait(5)
            seen.append(w.ledger.get("state"))
        return True, ""
    monkeypatch.setattr(pcrun.pcsnap, "push", push)
    assert _go(w, repo, "merge")[0] == 0
    assert seen == [None, "running"] and w.ledger["pc"] == "pc-b"


def test_a_lost_running_mark_goes_out_with_the_next_beat(repo):
    """`running` 이 사라진 행은 줄에 선 것으로 남아 뒤를 막는다 — 다음 소식에 다시 싣는다."""
    w = Line([far()], [turn("pc-b")])
    w.lose = 1
    w.polls = {"pc-b": [{"state": "running"}] * 8 + [{"state": "done", "rc": 0}]}
    assert _go(w, repo, "merge")[0] == 0
    marks = [(c[0], c[2].get("state")) for c in w.calls if c[1] == "run-update"]
    assert marks == [("lost", "running"), ("api", "running"), ("api", None), ("api", "done")]


# ── 계약 5 — 갈 PC 가 없다 ──────────────────────────────────────────────────

def test_the_reason_word_is_the_one_heavyline_says():
    row = {"id": 1, "cls": "merge", "repo": "a", "kind": "k", "came": 0, "pc": "", "called": 0, "running": False, "can": ()}
    assert heavyline.place(1, [row], 10) == (0, pcrun.NO_PC)


def test_no_pc_at_all_is_infra_for_merge_and_batch_without_tower(repo):
    _no_tower(repo)
    for priority in ("merge", "batch"):
        w = Line([far(takes=False, codes=("down",))], [NO_PC])
        rc, out = _go(w, repo, priority, deadline=600)
        assert rc == 69 and pcrun.DOWN_GRACE_S <= w.t < 200 and w.ledger["state"] == "failed" and w.ran() == []
        assert out.rstrip().splitlines()[-1].startswith("PC-RUN 인프라 실패 — PC 자리 없음 — 받는 PC 가 없다")


def test_a_merge_outlives_the_short_skip_of_its_only_pc(repo):
    """하나뿐인 PC 가 자리로 거절해 잠깐 뺀 동안은 갈 PC 가 없다 — 빼 두는 시간과 접는 시간이 같으니 다시 묻는 것이 먼저여야 한다."""
    w = Line([far()], [turn("pc-b")])
    w.answers = {"pc-b": [{"ok": False, "code": "busy", "reason": "글"}, {"ok": True, "state": "running"}]}
    real = w.api
    w.api = lambda a, f: (real(a, f), NO_PC)[1] if a == "run-turn" and f["skip"] else real(a, f)
    assert _go(w, repo, "merge")[0] == 0 and w.ran() == ["pc-b", "pc-b"] and w.t >= pcrun.TIGHT_RETRY_S


def test_session_with_no_pc_and_no_tower_row_runs_here_with_the_lock(repo):
    """등록부에 이 머신이 없거나 빼 둔 관제소 — 끝없이 기다리지 않고 잠금만 쥐고 이 머신에서 돈다(옛 방식의 「여기서 돈다」)."""
    for board in ([far(takes=False, codes=("down",))], [tower(takes=False, codes=("off",))]):
        w = Line(board, [NO_PC])
        assert _go(w, repo, "session", deadline=600)[0] == 0
        assert w.ran() == ["t"] and w.locked and pcrun.DOWN_GRACE_S <= w.t < 200 and w.ledger["state"] == "done"


def test_ref_with_no_pc_is_infra_even_for_a_session(repo, monkeypatch):
    monkeypatch.setattr(pcrun._Run, "resolve_ref", lambda self: setattr(self, "snap", {"sha": "c" * 40, "tree": "d" * 40}) or "")
    w = Line([tower()], [NO_PC])
    assert _go(w, repo, "session", ref="c" * 40)[0] == 69 and w.ran() == [] and w.ledger["state"] == "failed"


def test_no_pc_counts_only_while_it_lasts(repo):
    _no_tower(repo)
    gap = [NO_PC] * 10 + [turn(ahead=1, why="pc-b 가 비면 시작한다")]
    w = Line([far()], gap * 3 + [turn("pc-b")])
    assert _go(w, repo, "merge")[0] == 0 and w.ran() == ["pc-b"]


# ── 계약 6 — 콘솔이 안 닿는다 ───────────────────────────────────────────────

def test_console_restart_keeps_the_place(repo):
    w = Line([tower()], [turn(ahead=1, why="x")] + [DOWN] * 6 + [turn("t")])
    rc, out = _go(w, repo, "session")
    assert rc == 0 and len(w.forms("run-begin")) == 1 and w.ran() == ["t"] and out.count("콘솔에 못 닿음") == 1
    assert [c[1] if c[0] == "api" else c[0] for c in w.calls if c[0] == "local" or c[1] == "run-turn"] == ["run-turn"] * 8 + ["local"]


def test_blind_for_ten_minutes_runs_with_the_lock_only(repo):
    w = Line([tower()], [turn(ahead=1, why="x"), DOWN])
    rc, out = _go(w, repo, "session", deadline=600)
    assert rc == 0 and pcrun.LINE_BLIND_S <= w.t < pcrun.LINE_BLIND_S + 60 and w.ran() == ["t"] and w.locked
    assert "차례 없이" in out and w.ledger["state"] == "done"
    _locks_free()


def test_blind_waits_for_the_lock_until_the_deadline(repo):
    heavy = pcrun.heavy_slot(wait_s=0)
    w = Line([tower()], [DOWN])
    rc, _out = _go(w, repo, "batch", deadline=900)
    assert rc == 69 and w.ran() == [] and w.ledger["state"] == "failed" and 1500 <= w.t < 1600
    heavy.close()


def test_blind_does_not_hold_a_place_while_it_waits_for_the_lock(repo, monkeypatch):
    """차례 없이 가는 행이 소식을 이어 보내면, 묻지도 않으면서 줄 앞에 남아 뒤를 막는다."""
    monkeypatch.setattr(pcrun, "BOARD_S", 0.01)
    heavy = pcrun.heavy_slot(wait_s=0)
    w = Line([tower()], [DOWN])
    sleep, at = w.sleep, []

    def slow(s):
        sleep(s)
        if w.t > pcrun.LINE_BLIND_S + 100:
            at.append(len(w.forms("run-update")))
            threading.Event().wait(0.05)
            if len(at) == 3:
                heavy.close()
    w.sleep = slow
    assert _go(w, repo, "session")[0] == 0 and at == [0, 0, 0]


def test_blind_without_the_tower_is_infra(repo):
    _no_tower(repo)
    w = Line([far()], [DOWN])
    rc, out = _go(w, repo, "merge")
    assert rc == 69 and w.ran() == [] and "PC-RUN 인프라 실패 — 콘솔에 못 닿음" in out and w.ledger["state"] == "failed"


def test_vanished_row_opens_a_new_one(repo):
    w = Line([tower()], [turn(ahead=1, why="x"), GONE, turn("t")])
    assert _go(w, repo, "session")[0] == 0 and len(w.forms("run-begin")) == 2 and w.ran() == ["t"]


def test_console_that_lost_the_action_does_not_get_a_row_per_ask(repo):
    """줄을 모르는 옛 콘솔로 되돌아갔다 — 404 여도 행이 사라진 것이 아니다."""
    w = Line([tower()], [pcrun.ApiDown("HTTP 404 모르는 동작: run-turn")])
    assert _go(w, repo, "session")[0] == 0 and len(w.forms("run-begin")) == 1 and w.locked and w.t >= pcrun.LINE_BLIND_S


def test_unregistered_repo_has_no_row_and_goes_by_the_lock(repo):
    w = Line([tower()], [turn("t")])
    real = w.api
    w.api = lambda a, f: {**real(a, f), "repo": ""} if a == "list" else real(a, f)
    rc, out = _go(w, repo, "session")
    assert rc == 0 and w.t == 0 and w.locked and not w.forms("run-begin") and "등록 안 된 저장소다" in out


# ── 계약 7 — 처음부터 못 닿는다 ─────────────────────────────────────────────

def _mark():
    return os.path.join(config.PCRUN_SLOT_DIR, "line-on")


def test_first_list_down_uses_the_last_known_mode(repo):
    assert _go(Line([tower()], [turn("t")]), repo, "session")[0] == 0 and os.path.exists(_mark())
    w = Line([tower()], [turn("t")])
    w.down = True
    rc, _out = _go(w, repo, "session")                           # 끝내 안 닿는다 — 잠금만으로
    assert rc == 0 and w.t >= pcrun.LINE_BLIND_S and w.locked and w.ran() == ["t"]
    w = Line([tower()], [turn("t")])
    w.down = True
    sleep = w.sleep
    w.sleep = lambda s: (sleep(s), setattr(w, "down", w.t < 60))
    rc, out = _go(w, repo, "session")                            # 돌아왔다 — 행을 열고 차례를 받는다
    assert rc == 0 and 60 <= w.t < 100 and w.forms("run-turn") and w.ledger["state"] == "done" and "차례 없이" not in out

    off = Line([tower()])
    off.on = False
    assert _go(off, repo, "session")[0] == 0 and not os.path.exists(_mark())
    w = Line([tower()], [turn("t")])
    w.down = True
    rc, out = _go(w, repo, "session")                            # 꺼져 있었다 — 지금처럼 여기서
    assert rc == 0 and w.t == 0 and "PC-RUN 여기서 돈다 — 콘솔에 못 닿음" in out


# ── 계약 8 — 끊김, 그리고 꺼진 줄 ───────────────────────────────────────────

@pytest.mark.parametrize("stop", [KeyboardInterrupt, SystemExit])
def test_interrupt_while_waiting_closes_the_row(repo, stop):
    w = Line([tower()], [turn(ahead=1, why="x")])
    sleep = w.sleep

    def cut(s):
        sleep(s)
        if w.t >= 50:
            raise stop(69)
    w.sleep = cut
    with pytest.raises(stop):
        _go(w, repo, "session")
    assert w.ran() == [] and w.forms("run-update")[-1] == {"id": "1", "state": "cancelled"}


def test_interrupt_during_a_slow_start_ends_cancelled_after_the_beats(repo, monkeypatch):
    monkeypatch.setattr(pcrun, "BOARD_S", 0.01)
    w = Line([far()], [turn("pc-b")])

    def push(*a, **k):
        threading.Event().wait(0.1)
        raise SystemExit(69)
    monkeypatch.setattr(pcrun.pcsnap, "push", push)
    with pytest.raises(SystemExit):
        _go(w, repo, "merge")
    ups = w.forms("run-update")
    assert len(ups) > 1 and ups[-1] == {"id": "1", "state": "cancelled"} and w.ran() == []


def test_line_off_is_the_old_loop(repo):
    for board in ([tower()], [far()], []):
        w = Line(board)
        w.on = False
        assert _go(w, repo, "session")[0] == 0 and not w.forms("run-turn")
        assert all("line" not in r for r in w.reqs)


def test_line_turned_off_while_waiting_goes_back_to_the_old_loop(repo):
    """탈이 나 줄을 끄면 기다리던 실행도 빠져나온다. 남으면 옛 방식 실행이 `heavy.lock` 을 이어 쥐어 끝내 못 돈다."""
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    with open(pcrun.slot_path("heavy"), "a+") as old:
        fcntl.flock(old, fcntl.LOCK_SH)
        w = Line([tower()], [turn(ahead=1, why="x")] * 100 + [{"pc": "", "ahead": 0, "why": "", "off": True}])
        rc, out = _go(w, repo, "session", deadline=600)
    assert rc == 0 and w.ran() == ["t"] and out.count("한 줄이 꺼졌다") == 1 and w.ledger["state"] == "done"
    assert len(w.forms("run-turn")) == 101 and len(w.forms("run-begin")) == 1


@pytest.mark.parametrize("priority", ["session", "merge"])
def test_leaving_the_line_forgets_the_pcs_it_skipped_for_a_while(repo, priority):
    """줄에서 잠깐 뺀 타워를 옛 고리가 영영 뺀 것으로 읽지 않는다 — 머지는 69 로 접히고 세션은 타워 자리를 두고 부른 자리에서 돈다."""
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    old = open(pcrun.slot_path("heavy"), "a+")
    fcntl.flock(old, fcntl.LOCK_SH)
    w = Line([tower(), far()], [turn("t"), turn(ahead=1, why="x"), {"pc": "", "ahead": 0, "why": "", "off": True}])
    real = w.api

    def api(action, form):
        if action == "run-turn" and len(w.forms("run-turn")) == 2:
            old.close()
            w.runs = [{"id": 98, "pc": "pc-b", "caller": "merge", "state": "running"}]
        return real(action, form)
    w.api = api
    rc, out = _go(w, repo, priority)
    assert rc == 0 and w.ran() == ["t"] and w.forms("run-turn")[1]["skip"] == "t" and "타워 자리" in out


def test_picked_pc_is_the_only_one_it_waits_for(repo):
    """집은 PC 를 쓸 수 있으면 다른 PC 는 모두 `skip` 이다. 못 쓰면 한 번 말하고 차례에 맡긴다."""
    w = Line([far(), far("pc-c"), tower()], [turn(ahead=1, why="pc-b 가 비면 시작한다"), turn("pc-b")])
    rc, out = _go(w, repo, "session", pick="pc-b")
    assert rc == 0 and [f["skip"] for f in w.forms("run-turn")] == ["pc-c,t"] * 2 and "집은 PC" not in out
    w = Line([far(), tower()], [turn(ahead=1, why="x"), turn("pc-b")])
    rc, out = _go(w, repo, "session", pick="nope")
    assert rc == 0 and w.forms("run-turn")[0]["skip"] == ""
    assert out.count("집은 PC nope — 지금 못 쓴다") == 1
