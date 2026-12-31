"""집(작업자)에서 끝난 머지의 뒷일(이슈 #20676) — 수리 세션, 기다리던 이슈 깨우기, 세션 훅은 관제소가 하고, 두 번 하지 않는다."""
import contextlib
import contextvars
import json
import sqlite3
import types
import urllib.error

import pytest

import batch
import commits
import config
import dispatch
import farside
import gather
import defaults
import merge_queue
import merge_worker
import mergehome
import notify
import repo_jobs
import repohome
import repos
import sessguard
import tracker
from test_far_merge import REPAIR, q, w2, work  # noqa: F401 — 픽스처
from test_far_merge_ref import _sh
from test_far_tidy import road  # noqa: F401 — 픽스처
from test_farside import commit, git
from test_gather import HEADS, PC, lab  # noqa: F401 — 픽스처
from test_home_source import Home, hubs
from test_merge_worker import conn  # noqa: F401 — 픽스처

RESUME, NOTIFY, EMIT = merge_worker._resume_waiters, merge_worker._notify, notify.emit          # `q` 가 대역으로 바꾼다


class After(Home):
    """콘솔이 유닛을 띄우는 자리에서 바로 한다. `deaf` 면 찌르기가 안 닿는다."""

    def __init__(self, *a):
        super().__init__(*a)
        self.pokes, self.deaf, self.woke, self.launched = 0, False, [], []
        self.mp.setattr(merge_queue, "spawn_owed", lambda: bool(contextvars.Context().run(mergehome.pay)) or True)      # 딴 프로세스다
        self.mp.setattr(mergehome, "_look", lambda repo, pc: repohome.busy(repo))      # 창구의 서버는 잠금의 자리가 다르다
        self.mp.setattr(merge_worker, "_resume_waiters", RESUME)
        self.mp.setattr(batch, "resume_on_merge", self.resume)

    def resume(self, iid, sha, **kw):
        self.woke.append((merge_worker.owner.pc_name(), iid, sha, self.tip(self.lab.hub)))
        return batch.MergeResume(0, "")

    def request(self, name, path, *, data=None, timeout=15, **kw):
        if path != "api/gather/owed":
            return super().request(name, path, data=data, timeout=timeout, **kw)
        self.pokes += 1
        if self.deaf:
            raise urllib.error.URLError("끊겼다")
        return super().request(name, path, data=data, timeout=mergehome.HAND_SEC + 1, **kw)

    def pay(self):
        with self.at(""):
            return mergehome.pay()

    def owed(self):
        return [r[0] for r in self.q.conn.execute("SELECT key FROM setting WHERE key LIKE 'merge.owed.%'")]

    def repairs(self):
        """진짜 `launch_repair` — 띄우는 것만 대역이다."""
        def run(prompt, **kw):
            self.launched.append((merge_worker.owner.pc_name(), prompt, kw))
            return "수리", 1, "대역"
        self.mp.setattr(merge_worker, "launch_repair", REPAIR)
        self.mp.setattr(sessguard, "clear_for_launch", lambda *a, **k: (True, ""))
        self.mp.setattr(merge_worker.driver, "refusal", lambda *a: "")
        self.mp.setattr(dispatch, "run_claude", run)


@pytest.fixture
def home(q, lab, monkeypatch):  # noqa: F811
    return After(q, lab, monkeypatch)


# ── 깨우기 ──────────────────────────────────────────────────────────────────

def test_the_hub_wakes_the_waiters_after_it_has_the_landing(home, q, lab):  # noqa: F811
    work(lab, "x")
    q.ask("x")
    assert home.drain()["merged"] == 1
    (pc, iid, sha, seen), = home.woke
    assert pc == "" and iid == q.iid and _sh(lab.far, "rev-parse", sha).strip() == home.tip() == seen
    assert not home.owed() and home.pay() == []


def test_a_poke_that_is_not_heard_is_done_once_by_the_next_check(home, q, lab):  # noqa: F811
    home.deaf = True
    work(lab, "x")
    q.ask("x")
    assert home.drain()["merged"] == 1 and home.pokes == 1
    assert home.woke == [] and len(home.owed()) == 1
    home.pay()
    assert len(home.woke) == 1 and not home.owed()
    home.pay()
    assert len(home.woke) == 1


def test_waking_waits_until_the_landing_can_be_fetched(home, q, lab, monkeypatch):  # noqa: F811
    home.deaf = True
    work(lab, "x")
    q.ask("x")
    home.drain()
    with monkeypatch.context() as mp:
        def away(*a, **k):
            raise farside.Away("끊겼다")
        mp.setattr(gather, "pull", away)
        assert "미뤘다" in home.pay()[0] and home.woke == [] and home.owed()
    home.pay()
    assert len(home.woke) == 1


def test_two_payers_do_one_thing_once(home, q, lab):  # noqa: F811
    home.deaf = True
    work(lab, "x")
    q.ask("x")
    home.drain()
    inner = []
    do = mergehome._do
    home.mp.setattr(mergehome, "_do", lambda *a: (inner.append(mergehome.pay()), do(*a))[1])
    home.pay()
    assert len(inner) == 1 and "하는 중이다" in inner[0][0] and len(home.woke) == 1


def test_one_who_read_it_before_it_was_taken_does_nothing(home, q, lab):  # noqa: F811
    home.deaf = True
    work(lab, "x")
    q.ask("x")
    home.drain()
    key, = home.owed()
    value = tracker.setting_get(q.conn, key)
    items = [(key, value, json.loads(value))]
    with home.at(""):
        assert mergehome._pay(q.conn, items) == "했다"
        assert mergehome._pay(q.conn, items) == "다른 프로세스가 집었다"
    assert len(home.woke) == 1


def test_one_that_died_in_the_middle_is_said_and_not_done_again(home, q, lab):  # noqa: F811
    home.deaf = True
    work(lab, "x")
    q.ask("x")
    home.drain()
    key, = home.owed()
    job = json.loads(tracker.setting_get(q.conn, key))
    tracker.setting_set(q.conn, key, json.dumps({**job, "taken": 1.0}))
    assert "멈췄다" in home.pay()[0] and home.woke == [] and not home.owed()
    assert sum("했는지 모른다" in x for x in q.logs()) == 1


# ── 수리 세션 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("pc", ["-", "w2"])
def test_the_repair_of_a_foreign_branch_is_launched_by_the_hub_where_it_lives(home, q, lab, w2, pc):  # noqa: F811
    """집에 같은 이름의 워크트리가 있다 — 거기서 뜨면 딴 브랜치를 고친다."""
    mine, _sha = work(lab, "x", "one")
    there = lab.root / "far2"
    here, _ours = hubs(lab)
    w2.tree("x", "둘째", "f")
    commit(lab.far, "집의 것", name="three" if pc == "-" else "f")      # 충돌한다
    home.repairs()
    rid = q.ask("x", pc)
    out = home.drain()
    assert out["failed"] == 1 and q.req(rid)["state"] == "failed", (out, q.req(rid)["detail"])
    (at, prompt, kw), = home.launched
    assert at == "" and str(kw["cwd"]) == str(here if pc == "-" else there) != str(mine)
    assert kw.get("pc", "") == ("" if pc == "-" else pc)
    ref = f"refs/pc/{PC}/heads/main"
    assert f"git merge {ref}" in prompt and lab.ref(ref) == home.tip()
    assert ("에서 돈다.** 여기의" in prompt) and (f"`{pc}` 에서 돈다" in prompt) == (pc != "-")
    assert not home.owed()


def test_a_request_that_was_retried_gets_no_repair(home, q, lab):  # noqa: F811
    home.deaf = True
    home.repairs()
    work(lab, "x", "f")
    commit(lab.far, "집의 것", name="f")
    rid = q.ask("x")
    home.drain()
    assert home.owed() == [f"merge.owed.repair.{rid}"]
    tracker.merge_req_mark(q.conn, rid, "approved", "")
    assert "이미 다시 갔다" in home.pay()[0] and home.launched == [] and not home.owed()


def test_a_branch_that_was_asked_for_again_gets_no_repair(home, q, lab):  # noqa: F811
    """세션이 고쳐 다시 올렸다. 옛 요청은 `failed` 인 채이고 새 요청이 줄에 있다."""
    home.deaf = True
    home.repairs()
    work(lab, "x", "f")
    commit(lab.far, "집의 것", name="f")
    q.ask("x")
    home.drain()
    again = q.ask("x")
    assert "다시 등록됐" in home.pay()[0] and home.launched == [] and not home.owed()
    assert q.req(again)["state"] == "approved"


def test_the_same_name_of_another_pc_does_not_cancel_a_repair(home, q, lab, w2):  # noqa: F811
    home.deaf = True
    home.repairs()
    work(lab, "x", "f")
    commit(lab.far, "집의 것", name="f")
    q.ask("x")
    home.drain()
    w2.tree("x", "둘째", "two")
    q.ask("x", "w2")
    home.pay()
    assert len(home.launched) == 1


def test_too_many_reds_take_the_repair_back(home, q, lab, monkeypatch):  # noqa: F811
    defaults.put(q.conn, "gate.red_end", "notify")      # 상한에서 사람을 부르는 길을 잰다. 진단과 카드는 test_redfollow(#20837)
    monkeypatch.setattr(merge_worker, "REPAIR_RED_LIMIT", 0)
    defaults.put(q.conn, "gate.red_again", "off")      # 두 번째 판 없이 그 빨강에서 상한을 잰다(#20837)
    home.repairs()
    work(lab, "x", "one")
    commit(lab.far, "집의 것", name="ahead")
    q.red = ("one",)
    rid = q.ask("x")
    home.drain()
    assert q.req(rid)["state"] == "failed" and not any(".repair." in k for k in home.owed())
    home.pay()
    assert home.launched == [] and not home.owed() and [t for t, _m in q.notes].count("수리 연속 빨강") == 2       # 집이 찌르고 관제소가 보낸다
    assert any("[머지 수리 미발사]" in x for x in q.logs())


# ── 끝 상태와 뒷일은 함께 적힌다 ─────────────────────────────────────────────

class Dead(BaseException):
    """집이 꺼졌다."""


@pytest.mark.parametrize("red", [False, True])
def test_a_home_that_dies_right_after_the_mark_has_written_the_debt(home, q, lab, hooks, monkeypatch, red):  # noqa: F811
    home.repairs()
    work(lab, "x", "f")
    if red:
        commit(lab.far, "집의 것", name="f")
    rid = q.ask("x")
    with monkeypatch.context() as mp:
        def die(conn, rid, state):
            raise Dead
        mp.setattr(merge_worker, "_progress_finish", die)
        with pytest.raises(Dead):
            home.drain()
    assert q.req(rid)["state"] == ("failed" if red else "merged") and home.pokes == 0 and hooks == []
    assert sorted(home.owed()) == ([f"merge.owed.repair.{rid}"] if red else [f"merge.owed.hooks.{rid}", f"merge.owed.resume.{rid}"])
    home.pay()
    assert not home.owed()
    assert (len(home.launched), len(home.woke), [x[1] for x in hooks]) == ((1, 0, []) if red else (0, 1, ["session"]))


def test_neither_is_written_when_one_cannot_be(conn):  # noqa: F811
    iid = tracker.create(conn, "일", size="S")
    rid = tracker.merge_req_create(conn, iid, "x", "초록", repo="edge")
    with pytest.raises(sqlite3.Error):
        tracker.merge_req_mark(conn, rid, "merged", "abc", also=[("a", "1"), ("b", object())])
    assert not conn.in_transaction and tracker.merge_req(conn, rid)["state"] != "merged"
    assert tracker.setting_get(conn, "a", "") == ""
    assert not tracker.merge_req_mark_if(conn, rid, ("running",), "merged", also=[("a", "1")])
    assert tracker.setting_get(conn, "a", "") == ""


def test_a_landing_found_later_owes_the_same(home, q, lab, hooks, monkeypatch):  # noqa: F811
    """머지는 됐는데 적기 앞에 죽었다. 다음 워커가 재서 적는다."""
    work(lab, "x")
    rid = q.ask("x")
    with monkeypatch.context() as mp:
        def die(*a, **k):
            raise Dead
        mp.setattr(merge_worker, "_finish_merged", die)
        with pytest.raises(Dead):
            home.drain()
    assert q.req(rid)["state"] == "running" and not home.owed()
    q.conn.execute("UPDATE work SET lease_until='2000-01-01T00:00:00' WHERE state='running'")
    q.conn.commit()
    home.drain()
    assert q.req(rid)["state"] == "merged", q.req(rid)["detail"]
    home.pay()
    assert len(home.woke) == 1 and [x[1] for x in hooks] == ["session"] and not home.owed()


# ── 하다가 던진 일 ───────────────────────────────────────────────────────────

def _threw(*a, **k):
    raise sqlite3.OperationalError("database is locked")


def test_a_hook_that_threw_is_said_and_not_done_again(home, q, lab, hooks, monkeypatch):  # noqa: F811
    told = []
    monkeypatch.setattr(batch.notify, "emit", lambda *a, **k: told.append(k.get("body")) or 1)
    home.deaf = True
    work(lab, "x")
    q.ask("x")
    home.drain()
    with monkeypatch.context() as mp:
        mp.setattr(batch, "run_merge_hooks", _threw)
        home.pay()
    said = [x for x in q.logs() if "[머지 훅 실패]" in x]
    assert len(said) == 1 and "database is locked" in said[0] and "다시 하지 않는다" in said[0], q.logs()
    assert len([x for x in told if x and "database is locked" in x]) == 1 and not home.owed()
    assert home.pay() == [] and not [x for x in hooks if x[1] == "session"]


@pytest.mark.parametrize("what", ["resume", "repair"])
def test_the_other_two_say_it_with_their_own_head(home, q, lab, monkeypatch, what):  # noqa: F811
    home.deaf = True
    home.repairs()
    work(lab, "x", "f")
    if what == "repair":
        commit(lab.far, "집의 것", name="f")
    q.ask("x")
    home.drain()
    monkeypatch.setattr(merge_worker, "launch_repair" if what == "repair" else "_resume_waiters", _threw)
    home.pay()
    head = "[머지 수리 미발사]" if what == "repair" else "[머지 재개 실패]"
    assert len([x for x in q.logs() if x.startswith(head) and "database is locked" in x]) == 1, q.logs()
    assert [t for t, _m in q.notes if t == f"{mergehome.KINDS[what].name} 실패"] and not home.owed()


# ── 알림 ────────────────────────────────────────────────────────────────────

@pytest.fixture
def phone(home, monkeypatch):
    """워커가 폰에 낸 것 — (보낸 PC, 제목, 나머지 인자). 등록할 때 콘솔이 내는 「머지 대기」는 뺀다."""
    sent = []

    def emit(kind, title, **kw):
        if not title.startswith("🔀"):
            sent.append((merge_worker.owner.pc_name(), title, dict(kw, kind=kind)))
        return True
    monkeypatch.setattr(merge_worker, "_notify", NOTIFY)
    monkeypatch.setattr(notify, "emit", emit)
    return sent


def _held(home, lab):  # noqa: F811
    """집의 체크아웃에 남이 스테이지한 것이 있다."""
    (lab.far / "one").write_text("남의 것")
    git(lab.far, "add", "one")


def _gone(home, lab):  # noqa: F811
    git(lab.far, "worktree", "remove", "--force", str(work_at(lab)))
    git(lab.far, "branch", "-D", "x")


def _clash(home, lab):  # noqa: F811
    home.mp.setattr(merge_worker, "_git_merge_retrying_index_lock", lambda *a, **k: (
        128, "", "error: Unable to create '/x/.git/index.lock': File exists."))


def work_at(lab):  # noqa: F811
    out = _sh(lab.far, "worktree", "list", "--porcelain").split("\n\n")
    return next(x.split("\n")[0].removeprefix("worktree ") for x in out if x.strip().endswith("refs/heads/x"))


@pytest.mark.parametrize("deaf", [False, True])
@pytest.mark.parametrize("break_, title, state", [(_gone, "머지 실패", "failed"), (_held, "머지 보류", "approved"), (_clash, "머지 경합", "failed")])
def test_what_went_wrong_at_the_home_is_told_once_by_the_hub(home, q, lab, phone, break_, title, state, deaf):  # noqa: F811
    home.deaf = deaf
    work(lab, "x", "one")
    rid = q.ask("x")
    break_(home, lab)
    home.drain()
    assert q.req(rid)["state"] == state, q.req(rid)["detail"]
    if deaf:
        assert phone == [] and [k.rpartition(".")[0] for k in home.owed()] == [f"merge.owed.notify.{rid}"]
        home.pay()
    (pc, said, kw), = phone
    assert pc == "" and said == f"{title}: #{q.iid} x" and kw["refs"] == {"merge_request": rid} and kw["gist"]
    assert not home.owed() and home.pay() == [] and len(phone) == 1


def test_the_hub_says_exactly_what_the_home_would_have(home, q, lab, phone):  # noqa: F811
    """집이 관제소일 때의 부름과 글자까지 같다. id 없는 조각 행은 근거 없이 나간다."""
    rid = _asked(q, lab)
    calls = [(q.req(rid), "머지 보류", "가" * 300, dict(about="", gist="요지")),
             (q.req(rid), "머지 완료", "sha", dict(kind="merge")),
             (q.req(rid), "배포 실패", "꼬리", dict(kind="blocked", dedup="d1", sent_only=True)),
             ({"issue_id": q.iid, "branch": "x", "repo": "edge"}, "머지 확인 불가", "섰다", dict(kind="blocked", dedup="d2", of=rid))]
    with home.at(""):
        for row, title, text, kw in calls:
            merge_worker._notify(row, title, text, **kw)
    want, phone[:] = list(phone), []
    home.deaf = True
    with home.at(PC):
        for row, title, text, kw in calls:
            merge_worker._notify(row, title, text, **kw)
    assert phone == [] and len(home.owed()) == 4, "한 요청의 알림 여럿이 서로를 안 덮는다"
    home.pay()
    assert sorted(phone, key=str) == sorted(want, key=str) and len(want) == 4


def _asked(q, lab):  # noqa: F811
    work(lab, "x")
    return q.ask("x")


def _tell(home, row, title="머지 보류", text="까닭", **kw):
    with home.at(PC):
        merge_worker._notify(row, title, text, **kw)


def test_the_same_dedup_reaches_the_phone_once(home, q, lab, phone, monkeypatch):  # noqa: F811
    """막는 것은 지금처럼 원장이다 — 앞의 것을 이미 보냈어도, 아직 안 보냈어도 한 번이다."""
    sent = []
    monkeypatch.setattr(notify, "emit", EMIT)
    monkeypatch.setattr(notify, "_dispatch", lambda note: sent.append(note) or True)
    row = q.req(_asked(q, lab))
    home.deaf = True
    for _ in range(2):
        for text in ("하나", "둘"):
            _tell(home, row, text=text, kind="blocked", dedup="merge_uncertain:7")
        assert len(home.owed()) == 1
        home.pay()
    gates = [r[0] for r in q.conn.execute("SELECT gate FROM notification WHERE title LIKE '머지 보류%' ORDER BY id")]
    assert len(sent) == 1 and gates == ["", "dedup"] and not home.owed()


@pytest.mark.parametrize("was, now, told", [
    ("approved", "merged", 0), ("approved", "canceled", 0), ("approved", "failed", 0), ("approved", "running", 1), ("approved", "approved", 1),
    ("failed", "approved", 0), ("failed", "failed", 1), ("merged", "merged", 1)])
def test_a_notice_that_is_no_longer_so_is_taken_back(home, q, lab, phone, was, now, told):  # noqa: F811
    """`running` 은 아직 모르는 것이다 — 거두면 같은 까닭의 다음 보류는 다시 안 알려 끝내 안 들린다."""
    home.deaf = True
    rid = _asked(q, lab)
    tracker.merge_req_mark(q.conn, rid, was, "")
    _tell(home, q.req(rid))
    tracker.merge_req_mark(q.conn, rid, now, "")
    said, = home.pay()
    assert len(phone) == told and ("거뒀다" in said) == (not told) and not home.owed()


def test_a_held_one_that_landed_meanwhile_is_not_told(home, q, lab, phone):  # noqa: F811
    home.deaf = True
    work(lab, "x", "one")
    rid = q.ask("x")
    _held(home, lab)
    home.drain()
    git(lab.far, "rm", "-q", "-f", "--cached", "one")
    (lab.far / "one").unlink()
    assert home.drain()["merged"] == 1 and any("notify" in k for k in home.owed())
    home.pay()
    assert q.req(rid)["state"] == "merged" and phone == [] and len(home.woke) == 1 and not home.owed()


def test_a_notice_does_not_wait_for_the_landing(home, q, lab, phone, monkeypatch):  # noqa: F811
    home.deaf = True
    row = q.req(_asked(q, lab))
    _tell(home, row)

    def away(*a, **k):
        raise farside.Away("끊겼다")
    monkeypatch.setattr(gather, "pull", away)
    home.pay()
    assert len(phone) == 1


def test_two_payers_tell_it_once(home, q, lab, phone, monkeypatch):  # noqa: F811
    home.deaf = True
    _tell(home, q.req(_asked(q, lab)))
    inner, do = [], mergehome._do
    monkeypatch.setattr(mergehome, "_do", lambda *a: (inner.append(mergehome.pay()), do(*a))[1])
    home.pay()
    assert "하는 중이다" in inner[0][0] and len(phone) == 1 and not home.owed()


def test_one_that_died_while_telling_is_told_again(home, q, lab, phone):  # noqa: F811
    """보냈는지 모른다. 못 들은 실패보다 두 번 들은 실패가 낫다."""
    home.deaf = True
    _tell(home, q.req(_asked(q, lab)))
    key, = home.owed()
    tracker.setting_set(q.conn, key, json.dumps({**json.loads(tracker.setting_get(q.conn, key)), "taken": 1.0}))
    home.pay()
    assert [t for _pc, t, _kw in phone] == [f"머지 보류: #{q.iid} x"] and not home.owed()


def test_one_that_keeps_dying_while_telling_is_written_down_after_three_more_tries(home, q, lab, phone, monkeypatch):  # noqa: F811
    """보내다 죽는 알림을 끝없이 집지 않는다. 제목과 글은 이슈에 남는다."""
    home.deaf = True
    _tell(home, q.req(_asked(q, lab)), text="까닭 글")
    key, = home.owed()

    class Died(BaseException):
        pass

    def die(*_a):
        raise Died
    monkeypatch.setattr(mergehome, "_do", die)
    for _ in range(1 + mergehome.TELL_AGAIN):
        with pytest.raises(Died):
            home.pay()
        tracker.setting_set(q.conn, key, json.dumps({**json.loads(tracker.setting_get(q.conn, key)), "taken": 1.0}))
    home.pay()
    said, = [x for x in q.logs() if x.startswith("[머지 알림 실패]")]
    assert mergehome.TELL_AGAIN == 3 and "머지 보류 — 까닭 글" in said and not home.owed()


@contextlib.contextmanager
def _cut_after_the_state():
    """요청의 상태가 적힌 바로 뒤에 집의 DB 문이 끊긴다."""
    real = tracker._commit_with
    with pytest.MonkeyPatch.context() as mp:
        def commit_with(conn, cur, also):
            done = real(conn, cur, also)
            if not conn.execute("SELECT 1 FROM merge_request WHERE state='running'").fetchone():       # 집는 것도 이 길이다
                for name in ("connect", "setting_set", "add_log", "_commit_with"):
                    mp.setattr(tracker, name, _threw)
            return done
        mp.setattr(tracker, "_commit_with", commit_with)
        yield


@pytest.mark.parametrize("break_, title, state", [(_gone, "머지 실패", "failed"), (_held, "머지 보류", "approved"), (_clash, "머지 경합", "failed")])
def test_a_door_that_breaks_right_after_the_state_does_not_lose_the_notice(home, q, lab, phone, break_, title, state):  # noqa: F811
    home.deaf = True
    work(lab, "x", "one")
    rid = q.ask("x")
    break_(home, lab)
    with home.at(PC), _cut_after_the_state():
        try:
            q.drain()
        except sqlite3.Error:
            pass                            # 패스의 나머지는 문 없이 못 간다
    assert q.req(rid)["state"] == state and phone == []
    home.pay()
    if state == "approved":                 # 같은 까닭의 다음 보류는 안 알린다
        home.drain()
        home.pay()
    assert [t for _pc, t, _kw in phone] == [f"{title}: #{q.iid} x"] and not home.owed()


def _rider(c, row):
    r = merge_worker.Rider(row, "보류(1/3): 움직였다", note=merge_worker._note(row, "머지 보류", "보류(1/3): 움직였다", about="", gist="요지"))
    merge_worker._get_off(c, [r])


ENDS = {
    "처리 오류": lambda c, row: merge_worker._fail_crashed_row(c, row, "터졌다"),
    "먼 보류": lambda c, row: merge_worker._hold_far(c, row["id"], row, "w2 에 닿지 않아 — 까닭", ""),
    "늦은 실패": lambda c, row: merge_worker._late_failed(c, row, row["branch"]),
    "보류": lambda c, row: merge_worker._hold_next(c, row["id"], row, "", "보류: 원격 실패"),
    "거듭 보류": lambda c, row: merge_worker._fail_holds(c, row["id"], row, "원격 실패"),
    "대기": lambda c, row: merge_worker._wait_held(c, row["id"], row, "대기: 같은 트리", ""),
    "스테이지 보류": lambda c, row: merge_worker._hold_plain(c, row["id"], row, "겹쳤다", ""),
    "연속 빨강": lambda c, row: merge_worker._many_reds(c, row["id"], row, "수리 연속 빨강", "3회 졌다"),
    "태운 요청": _rider,
}


@pytest.mark.parametrize("end", ENDS)
def test_every_end_writes_its_notice_with_the_state(home, q, lab, phone, monkeypatch, end):  # noqa: F811
    """상태를 적은 바로 뒤에 집의 문이 끊긴다."""
    home.deaf = True
    rid = _asked(q, lab)
    tracker.merge_req_mark(q.conn, rid, "running", "처리 중")
    if end == "연속 빨강":
        tracker.merge_req_mark(q.conn, rid, "failed", "빨강", [mergehome.debt("repair", "edge", rid, verdict="gate_red", detail="빨강")])
    with home.at(PC), _cut_after_the_state():
        ENDS[end](q.conn, q.req(rid))
    assert [k.rpartition(".")[0] for k in home.owed()] == [f"merge.owed.notify.{rid}"] and phone == []
    home.pay()
    assert len(phone) == 1 and not home.owed()


def test_a_ridden_request_that_was_cancelled_is_not_told(home, q, lab, phone):  # noqa: F811
    rid = _asked(q, lab)
    tracker.merge_req_mark(q.conn, rid, "canceled", "")
    with home.at(PC):
        _rider(q.conn, q.req(rid))
    assert not home.owed() and phone == [] and home.pokes == 0


def test_a_state_that_could_not_be_written_still_tells(home, q, lab, phone, monkeypatch):  # noqa: F811
    home.deaf = True
    rid = _asked(q, lab)
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "merge_req_mark", _threw)
        with home.at(PC):
            merge_worker._fail_crashed_row(q.conn, q.req(rid), "터졌다")
    home.pay()
    assert q.req(rid)["state"] == "approved" and len(phone) == 1


def test_a_notice_that_could_not_be_written_is_logged_and_does_not_stop_the_queue(home, q, lab, phone, monkeypatch, capsys):  # noqa: F811
    row = q.req(_asked(q, lab))
    with monkeypatch.context() as mp:
        mp.setattr(tracker, "setting_set", _threw)
        _tell(home, row)
    err = capsys.readouterr().err
    assert "머지 보류" in err and "database is locked" in err and home.pokes == 0 and phone == []


def test_a_landing_notice_does_not_wake_the_hub_early(home, q, lab, phone):  # noqa: F811
    """「머지 완료」는 치우기와 커밋 기록 앞에서 난다. 여기서 찌르면 함께 적힌 깨우기가 먼저 나간다."""
    _tell(home, q.req(_asked(q, lab)), "머지 완료(타임아웃)", kind="merge")
    assert home.pokes == 0 and len(home.owed()) == 1 and phone == []


# ── 머지 훅 ─────────────────────────────────────────────────────────────────

@pytest.fixture
def hooks(home, monkeypatch):
    """세션 훅 하나와 명령 훅 하나."""
    task = lambda action: types.SimpleNamespace(key=action, action=action, detach=False, timeout=9, trigger="merge", lock=True)  # noqa: E731
    ran = []
    monkeypatch.setattr(batch, "merge_hook_jobs", lambda c, repo: [dict(id=i, key=k, name=k, repo_key=repo) for i, k in ((1, "session"), (2, "command"))])
    monkeypatch.setattr(repos, "manifest", lambda c, repo: object())
    monkeypatch.setattr(repo_jobs, "task_key_of", lambda repo, key: key)
    monkeypatch.setattr(repo_jobs, "find", lambda m, trig, key: task(key))
    monkeypatch.setattr(repo_jobs, "payload_for", lambda *a: {})
    monkeypatch.setattr(tracker, "batch_mark_run", lambda *a, **k: None)
    run = batch.work.run
    monkeypatch.setattr(batch.work, "run", lambda kind, *a, **k: (ran.append((merge_worker.owner.pc_name(), kind)), (True, "됐다"))[1]
                        if kind == "command" else run(kind, *a, **k))
    monkeypatch.setattr(batch, "_launch", lambda job, *a, prefix="", **k: (ran.append((merge_worker.owner.pc_name(), job["key"], prefix)), (True, "떴다", True))[1])
    return ran


def test_commands_run_at_the_home_and_sessions_at_the_hub(home, q, lab, hooks):  # noqa: F811
    work(lab, "x")
    q.ask("x")
    out = home.drain()
    assert (PC, "command") in hooks and [x[0] for x in hooks if x[1] == "session"] == [""] and len(hooks) == 2
    assert f"머지 1건(#{q.iid})" in next(x for x in hooks if x[1] == "session")[2]
    assert any("시켰다" in x for x in out["hooks"]["edge"])


def test_a_pass_that_could_not_say_it_ended_is_seen_to_have_ended(home, q, lab, hooks, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mergehome, "ready", lambda *a: (_ for _ in ()).throw(OSError("문이 닫혔다")))
    work(lab, "x")
    q.ask("x")
    out = home.drain()
    assert out["merged"] == 1 and any("다음 점검이 한다" in x for x in out["hooks"]["edge"])
    assert [x[1] for x in hooks] == ["command"]
    home.pay()
    assert [x[1] for x in hooks] == ["command", "session"] and not home.owed()


def test_hooks_wait_for_the_pass_and_run_once_for_all_of_it(home, q, lab, hooks, monkeypatch):  # noqa: F811
    """깨우기를 찌른 것이 훅까지 하면 요청마다 돌고, 집의 push 와 명령 훅보다 먼저 돈다."""
    seen = []
    finish = merge_worker._finish_merged

    def look(*a, **k):
        got = finish(*a, **k)
        seen.append([x[1] for x in hooks])
        return got
    monkeypatch.setattr(merge_worker, "_finish_merged", look)
    work(lab, "x")
    a = q.ask("x")
    git(lab.far, "branch", "y", "x")
    git(lab.far, "worktree", "add", "-q", str(lab.root / "far-y"), "y")
    commit(lab.root / "far-y", "둘", name="y")
    b = q.ask("y")
    assert home.drain()["merged"] == 2, (q.req(a)["detail"], q.req(b)["detail"])
    assert seen == [[], []] and [x[1] for x in hooks] == ["command", "session"] and len(home.woke) == 2
    assert "머지 2건" in next(x for x in hooks if x[1] == "session")[2] and not home.owed()


def test_waiting_hooks_outside_the_lock_are_fired_at_the_home(home, q, monkeypatch):  # noqa: F811
    fired, woken = [], []
    monkeypatch.setattr(batch, "merge_hook_jobs", lambda c, repo: [dict(id=1, key="k", name="k", repo_key=repo, hook_due="2026-01-01T00:00:00")])
    monkeypatch.setattr(batch, "_fire_merge_hook", lambda c, job: (fired.append(merge_worker.owner.pc_name()), (True, "떴다"))[1])
    monkeypatch.setattr(mergehome, "spawn", lambda repo, pc: woken.append((repo, pc)) or "")
    with home.at(""):
        assert batch.fire_merge_hooks("edge") == [] and not fired and woken == [("edge", PC)]
    home.drain()                                                # 머지가 없어도 깨운 워커가 줍는다
    assert fired == [PC]


def test_a_locking_job_of_a_repository_that_lives_elsewhere_says_so(home, q, monkeypatch):  # noqa: F811
    took = []
    task = types.SimpleNamespace(key="k", action="command", detach=False, timeout=9, trigger="schedule", lock=True)
    monkeypatch.setattr(tracker, "batch_job", lambda c, jid: dict(id=jid, key="k", name="k", repo_key="edge", trigger="schedule"))
    monkeypatch.setattr(batch, "_repo_task", lambda job: (task, "", ""))
    monkeypatch.setattr(merge_worker, "acquire_lock", lambda repo: took.append(repo))
    marked = []
    monkeypatch.setattr(tracker, "batch_mark_run", lambda c, jid, sid, slot, ok, detail: marked.append((ok, detail)))
    monkeypatch.setattr(batch, "_alert_failed", lambda *a: pytest.fail("돌 때마다 알린다"))
    with home.at(""):
        ok, why = batch.run_repo_job(1, "")
    assert ok is None and f"머지는 {PC} 에서 돈다" in why and "아직 못 돌린다" in why and not took
    assert marked == [(True, why)]
    assert batch._run_word(dict(key="k", repo_key="edge"), dict(ok=1, detail=why)) == batch.SKIP_LABEL


# ── 정리 ────────────────────────────────────────────────────────────────────

def test_the_fetched_branch_goes_from_the_home_once_it_has_landed(home, q, lab, w2):  # noqa: F811
    ref = "refs/pc/w2/heads/"
    w2.tree("y", "남의 것", "why")
    other = _sh(lab.far, "rev-parse", "main").strip()
    git(lab.far, "update-ref", ref + "z", other)
    q.ask("y", "w2")
    assert home.drain()["merged"] == 1
    assert not lab.ref(ref + "y", lab.far) and lab.ref(ref + "z", lab.far) == other


def test_a_fetched_branch_that_moved_after_the_landing_stays(home, lab):  # noqa: F811
    old, new = _sh(lab.far, "rev-parse", "main").strip(), commit(lab.far, "새", name="n")
    git(lab.far, "update-ref", "refs/pc/w2/heads/y", new)
    with home.at(PC):
        mergehome.drop_landed("edge", "refs/pc/w2/heads/y", old)
        assert lab.ref("refs/pc/w2/heads/y", lab.far) == new
        mergehome.drop_landed("edge", HEADS + "main", new)
        assert home.tip() == new


@pytest.mark.parametrize("pc, dirty", [(PC, False), ("w2", False), (PC, True)])
def test_the_hub_tidies_the_worktree_where_it_lives(home, q, lab, w2, road, monkeypatch, pc, dirty):  # noqa: F811
    """원천이 집이든 셋째 PC 든 관제소가 깨우면서 그 PC 에 두 걸음을 시킨다. 착지한 끝은 집에서 받은 기준 브랜치로 잰다."""
    if dirty:
        soil(lab)
    _at, sha = work(lab, "x", "one")
    if pc == "w2":
        sha = w2.tree("x", "둘째", "two")
    asked = []
    monkeypatch.setattr(merge_worker, "_far_trees", lambda to, name, trees: (asked.append((to, name, trees)), (
        [{"head": sha, "path": "/srv/x", "backup": "/srv/b"}] if name == "wt_keep" else [{"removed": True}], "", False))[1])
    rid = q.ask("x", pc)
    home.deaf = True
    assert home.drain()["merged"] == 1 and not asked, "집에서는 안 치운다"
    home.pay()
    assert len(home.woke) == 1 and all(t[0]["work"] for _to, name, t in asked if name == "wt_drop"), "착지 바로 뒤라 손댄 것도 백업하고 지운다"
    assert [(to, name) for to, name, _t in asked] == [(pc, "wt_keep"), (pc, "wt_drop")], q.req(rid)
    assert asked[0][2][0]["tip"] == asked[1][2][0]["sha"] == sha


def soil(lab):  # noqa: F811
    """관제소의 본체에 커밋 안 한 추적 파일 — 기준 브랜치가 집을 못 따라간다."""
    git(lab.hub, "config", "user.name", "t")
    git(lab.hub, "config", "user.email", "t@t")
    commit(lab.hub, "손대기 앞", name="dirty")
    git(lab.hub, "push", "-q", "origin", "main")
    git(lab.far, "pull", "-q", "origin", "main")
    (lab.hub / "dirty").write_text("손댄 것")


@pytest.mark.parametrize("dirty", [False, True])
def test_the_hub_reads_the_home_s_base_when_its_own_cannot_follow(home, q, lab, monkeypatch, dirty):  # noqa: F811
    """관제소의 워크트리 정리와 화면이 「들었나」를 집에서 받은 기준 브랜치에 묻는다."""
    if dirty:
        soil(lab)
    hubs(lab)
    rid = q.ask("x", "-")
    assert home.drain()["merged"] == 1
    home.pay()
    sha = q.req(rid)["detail"].split()[0]
    with home.at(""):
        assert home.tip(lab.hub).startswith(sha) is not dirty
        assert merge_worker._merged_tip("edge", str(lab.hub), "main", sha)
        merge_queue._IN_BASE_MEMO.clear()
        monkeypatch.setattr(merge_queue, "_git", lambda path, *a, **k: merge_worker._git(path, *a)[:2])      # conftest 가 막는다
        assert merge_queue.branch_in_base(dict(q.req(rid), head_sha="")) is True
        monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: [])
        monkeypatch.setitem(config.MERGE_REPOS["edge"], "slots", False)
        out = merge_worker.sweep_leftover_worktrees(q.conn)
    assert out["removed"] == 1 and not (lab.root / "here-x").exists(), out


# ── 한 PC ───────────────────────────────────────────────────────────────────

def test_only_the_home_may_poke(home):
    with home.at(""):
        for told in ("", "w2"):
            code, got = mergehome.handle_api("owed", {"repo": ["edge"]}, told)
            assert code == 200 and got["ok"] is False and got["code"] == "refused"
        assert mergehome.handle_api("owed", {"repo": ["edge"]}, PC)[1] == {"ok": True}


def test_one_pc_writes_down_nothing(q, lab, monkeypatch):  # noqa: F811
    for name in ("debt", "poke", "ready", "forgive", "tell"):
        monkeypatch.setattr(mergehome, name, lambda *a, **k: pytest.fail("한 PC 다"))
    monkeypatch.setattr(mergehome, "where", lambda repo: None)
    woke = []
    monkeypatch.setattr(merge_worker, "_resume_waiters", RESUME)
    monkeypatch.setattr(batch, "resume_on_merge", lambda iid, sha, **k: woke.append(iid) or batch.MergeResume(0, ""))
    at = lab.root / "here"
    git(lab.hub, "worktree", "add", "-q", "-b", "x", str(at))
    commit(at, "하나", name="x")
    q.ask("x", "-")
    assert q.drain()["merged"] == 1 and woke == [q.iid]
    assert config.MERGE_REPOS["edge"].get("home", "") == ""


# ── 전체 시험 ───────────────────────────────────────────────────────────────

def test_the_main_check_tests_a_repository_that_lives_elsewhere_only_at_the_same_end(home, lab, tmp_path, capsys, monkeypatch):  # noqa: F811
    import maincheck
    monkeypatch.setattr(maincheck, "_run", lambda *a, **k: 0)
    with home.at(""):
        assert maincheck.run(str(lab.hub), str(tmp_path / "s.json")) == 0
    commit(lab.hub, "관제소에만 있는 것", name="own")
    with home.at(""):
        assert maincheck.run(str(lab.hub), str(tmp_path / "s.json")) == 2
    assert f"집이 {PC} 다" in capsys.readouterr().out
    config.MERGE_REPOS["edge"]["home"] = ""
    lab.home = ""
    with home.at(""):
        assert maincheck.run(str(lab.hub), str(tmp_path / "s.json")) == 0
        assert maincheck.run(str(tmp_path), str(tmp_path / "s.json")) == 0


@pytest.mark.parametrize("dirty", [False, True])
def test_the_commit_list_reads_the_landing_by_the_home_while_the_hub_base_lags(home, q, lab, dirty):  # noqa: F811
    """관제소의 기준 브랜치가 집을 못 따라가도 착지한 커밋은 「미머지」가 아니고 머지 커밋이 목록에 선다."""
    if dirty:
        soil(lab)
    at, _sha = hubs(lab)
    git(at, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "[#1] 일")
    rid = q.ask("x", "-")
    assert home.drain()["merged"] == 1
    home.pay()
    with home.at(""):
        rows, err = commits._repo_rows("edge", dict(config.merge_repo("edge")))
    got = {r["sha"]: r for r in rows}
    merge = home.tip()
    assert not err and merge in got, (err, merge, rows)
    assert [r["unmerged"] for r in rows if r["subject"] == "[#1] 일"] == [False] and not got[merge]["unmerged"]


def test_a_commit_made_straight_on_the_hub_base_is_not_unmerged(home, lab):
    """집이 다른 PC 여도 관제소의 기준 브랜치에 있는 커밋은 「미머지」가 아니다."""
    git(lab.hub, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "[#2] 허브 직접")
    with home.at(""):
        rows, err = commits._repo_rows("edge", dict(config.merge_repo("edge")))
    assert not err and [r["unmerged"] for r in rows if r["subject"] == "[#2] 허브 직접"] == [False], rows
