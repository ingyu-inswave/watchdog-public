"""저장소의 집을 옮긴다(이슈 #20676) — 옛 집에서 머지가 도는 동안과 새 집이 채비가 안 된 동안은 안 옮기나, 못 옮긴 뒤에 남는 것이 없나.

두 PC 의 저장소와 git, 창구의 서버가 진짜다. 작업자의 홈을 따로 주어 머지 잠금도 PC 마다 다르다."""
import contextlib
import fcntl
import importlib.machinery
import importlib.util
import os
import sqlite3

import pytest

import config
import errand
import farside
import gather
import merge_queue
import merge_worker
import pcs
import repohome
import repos
import test_farside
import tracker
from test_farside import commit, git
from test_gather import PC, WD, lab  # noqa: F401 — 픽스처

SPEC = {"label": "e", "base": "main", "gate": [], "gate_cwd": "", "gate_marks": (), "slots": False}
PCS = [("hub1", "local", "session"), (PC, "me@w1", "session"), ("w2", "me@w2", "session"), ("runner", "me@r", "run")]


@pytest.fixture
def far_home(tmp_path, monkeypatch):
    """작업자의 홈 — 창구의 서버가 뜨기 전에 준다. 안 주면 이 머신의 진짜 머지 잠금을 쥔다."""
    monkeypatch.setitem(test_farside.CLEAN, "HOME", str(tmp_path))
    return tmp_path


@pytest.fixture
def site(far_home, lab, monkeypatch):  # noqa: F811
    """관제소 `hub1` 과 작업자 `w1` 에 같은 저장소가 있다. `site.spec` 을 고치면 선언이 바뀐 것이다."""
    lab.locks = far_home / ".watchdog"
    lab.conn = tracker.connect()
    for i, (name, ssh, jobs) in enumerate(PCS):
        lab.conn.execute("INSERT INTO pc(name, ssh, jobs, rank, created, updated) VALUES (?,?,?,?,'','')", (name, ssh, jobs, i))
    lab.conn.execute("INSERT OR REPLACE INTO repo(key, base, enabled, created, updated) VALUES ('edge', 'main', 1, '', '')")
    lab.conn.commit()
    lab.spec = {**SPEC, "path": str(lab.hub)}
    hub_rows = config._registry_rows

    def rows():
        lab.home = repos.get(lab.conn, "edge")["home"]
        return hub_rows()
    monkeypatch.setattr(config, "_registry_rows", rows)
    monkeypatch.setattr(config, "MERGE_REPOS", {"edge": lab.spec})
    monkeypatch.setattr(config, "SELF_REPO", ("other", ""), raising=False)
    monkeypatch.setattr(repohome, "COPY_SEC", 3)

    def call(pc, name, args, **kw):
        assert (pc, name) == (PC, "base")
        return {"why": gather.follow_base(str(lab.far), "main", args["sha"])}
    monkeypatch.setattr(errand, "call", call)

    def told(home):
        """작업자의 작은 사본."""
        with contextlib.closing(sqlite3.connect(lab.root / "tracker.db")) as c:
            if "home" not in [r[1] for r in c.execute("PRAGMA table_info(repo)")]:
                c.execute("ALTER TABLE repo ADD COLUMN home TEXT")
            c.execute("UPDATE repo SET home=?", (home,))
            c.commit()
    lab.slim = told
    told("")
    yield lab
    lab.conn.close()


def _home(site):
    return repos.get(site.conn, "edge")["home"]


def _no(site, pc, *words):
    """거절이고 아무것도 안 바뀌었다 → 그 한 문장."""
    was = _home(site)
    code, got = repohome.handle_api({"repo": "edge", "pc": pc})
    assert code == 400 and _home(site) == was, got
    assert all(w in got["error"] for w in words), got["error"]
    assert "\n" not in got["error"] and " — " in got["error"], "까닭과 할 일이 한 문장이다"
    free = merge_worker.acquire_lock("edge")
    if free:
        free.close()
    return got["error"]


def _row(site, state):
    site.conn.execute("INSERT INTO merge_request(issue_id, repo, branch, base, state, created, updated) VALUES (1,'edge','b','main',?,'','')", (state,))
    site.conn.commit()


@contextlib.contextmanager
def _far_lock(site):
    """작업자에서 도는 머지 워커."""
    site.locks.mkdir(exist_ok=True)
    with open(site.locks / "merge-worker.edge.lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


# ── 옮긴다 ──────────────────────────────────────────────────────────────────

def test_the_home_moves_there_and_back(site):
    new = commit(site.hub, "둘")
    _row(site, "approved")                              # 기다리는 요청은 새 집에서 이어 간다
    code, got = repohome.handle_api({"repo": "edge", "pc": PC})
    assert code == 200 and "hub1 에서 w1 로" in got["text"] and _home(site) == PC
    assert site.ref("refs/heads/main", site.far) == new, "뒤처진 새 집을 먼저 맞췄다"
    assert repohome.handle_api({"repo": "edge", "pc": PC})[1]["text"].endswith("이미 w1 에 있다")
    site.slim("")                                       # 새 집이 w1 의 작은 사본에 이미 닿았다
    more = commit(site.far, "셋")
    code, got = repohome.handle_api({"repo": "edge", "pc": "hub1"})
    assert code == 200 and "못 들었다" not in got["text"] and _home(site) == "" and site.ref("refs/heads/main") == more
    lock = merge_worker.acquire_lock("edge")
    assert lock and repohome.look("edge")["busy"] is True, "잠금은 놓았고, 누가 쥔 것은 안 잡고도 보인다"
    lock.close()


def test_the_lock_there_is_held_until_that_pc_hears_of_the_new_home(site, monkeypatch):
    """작업자의 워커는 작은 사본에서 집을 읽는다. 먼저 놓으면 옛 집이 제가 집인 줄 알고 머지한다."""
    repos.set_home(site.conn, "edge", PC)
    site.slim(PC)
    seen = []
    ask = repohome._at

    def at(pc, key, push=False):
        got = ask(pc, key, push)
        if _home(site) == "":
            seen.append((got["home"], got["busy"]))
            if len(seen) == 2:
                site.slim("")
        return got
    monkeypatch.setattr(repohome, "_at", at)
    assert repohome.handle_api({"repo": "edge", "pc": "hub1"})[0] == 200
    assert seen == [(PC, True), (PC, True), ("", True)]
    monkeypatch.setattr(repohome, "_at", ask)
    for _ in range(50):
        if not ask(PC, "edge")["busy"]:
            break
    else:
        pytest.fail("잠금이 남았다")


def test_an_old_home_that_never_hears_is_told(site):
    repos.set_home(site.conn, "edge", PC)
    site.slim(PC)
    code, got = repohome.handle_api({"repo": "edge", "pc": "hub1"})
    assert code == 200 and "못 들었다" in got["text"] and _home(site) == ""


def _spawns(site, monkeypatch, heard_after):
    """새 집은 `heard_after` 번 물은 뒤에야 제가 집인 줄 안다. 그때마다 띄우기를 받았다면 어땠나를 적는다."""
    seen, asked, ask = [], [], repohome._at

    def at(pc, key, push=False):
        if pc == PC and _home(site) == PC:
            asked.append(pc)
            if len(asked) == heard_after:
                site.slim(PC)
        return ask(pc, key, push)
    monkeypatch.setattr(repohome, "_at", at)

    def spawn(repo):
        free = merge_worker.acquire_lock(repo)
        seen.append((repo, ask(PC, repo)["home"], bool(free)))
        free and free.close()
        return True
    monkeypatch.setattr(merge_queue, "spawn_worker", spawn)
    return seen


def test_what_waits_starts_at_the_new_home_as_soon_as_it_has_heard(site, monkeypatch):
    """새 집이 못 들은 동안 부르면 거절하고, 기다리는 요청은 5분 점검까지 선다."""
    seen = _spawns(site, monkeypatch, 2)
    _row(site, "approved")
    code, got = repohome.handle_api({"repo": "edge", "pc": PC})
    assert code == 200 and "못 들었다" not in got["text"]
    assert seen == [("edge", PC, True)], "새 집이 들은 뒤에, 잠금을 놓고 한 번"


def test_a_request_that_came_while_the_new_home_was_hearing_starts_too(site, monkeypatch):
    seen = _spawns(site, monkeypatch, 2)
    unheard = repohome._unheard

    def late(*a):
        _row(site, "approved")
        return unheard(*a)
    monkeypatch.setattr(repohome, "_unheard", late)
    assert repohome.handle_api({"repo": "edge", "pc": PC})[0] == 200 and len(seen) == 1


def test_a_moved_home_is_not_told_as_a_failure_when_the_start_throws(site, monkeypatch):
    def broken(*a):
        raise sqlite3.OperationalError("database is locked: ")
    _spawns(site, monkeypatch, 1)
    monkeypatch.setattr(repohome, "_begin", broken)
    code, got = repohome.handle_api({"repo": "edge", "pc": PC})
    assert code == 200 and "w1 로" in got["text"] and _home(site) == PC


def test_nothing_starts_when_nothing_waits(site, monkeypatch):
    seen = _spawns(site, monkeypatch, 1)
    assert repohome.handle_api({"repo": "edge", "pc": PC})[0] == 200 and not seen


def test_a_new_home_that_never_hears_is_told_and_not_asked_to_start(site, monkeypatch):
    seen = _spawns(site, monkeypatch, 99)
    _row(site, "approved")
    code, got = repohome.handle_api({"repo": "edge", "pc": PC})
    assert code == 200 and f"{PC} 은 아직 이 말을 못 들었다" in got["text"] and _home(site) == PC and not seen


# ── 도는 머지 ───────────────────────────────────────────────────────────────

def test_a_running_merge_keeps_the_home_on_either_side(site):
    lock = merge_worker.acquire_lock("edge")
    _no(site, PC, "hub1", "돌고 있다")
    lock.close()
    repos.set_home(site.conn, "edge", PC)
    with _far_lock(site):
        _no(site, "hub1", "w1", "돌고 있다")


@pytest.mark.parametrize("home", ["", PC])
def test_a_worker_that_starts_after_the_look_still_wins(site, monkeypatch, home):
    """보고 난 뒤에 뜬 워커는 잠금에서 걸린다."""
    repos.set_home(site.conn, "edge", home)
    with contextlib.ExitStack() as late:
        follow = repohome._follow

        def slow(*a):
            why = follow(*a)
            if home:
                late.enter_context(_far_lock(site))
            else:
                late.callback(merge_worker.acquire_lock("edge").close)
            return why
        monkeypatch.setattr(repohome, "_follow", slow)
        _no(site, "hub1" if home else PC, "돌고 있다")


def test_the_last_question_to_the_old_home_is_asked_with_the_database_taken(site, monkeypatch):
    """묻고 나서 DB 를 기다리면 그 사이에 옛 집의 워커가 옛 집을 읽는다."""
    held, inside = repohome._held, []

    @contextlib.contextmanager
    def watched(*a):
        with held(*a) as still:
            yield lambda: inside.append(site.conn.in_transaction) or still()
    monkeypatch.setattr(repohome, "_held", watched)
    repohome.change(site.conn, "edge", PC)
    assert inside == [True] and repos.get(site.conn, "edge")["home"] == PC


def test_a_taken_row_keeps_the_home(site, monkeypatch):
    _row(site, "running")
    assert "머지 큐 1 이" in _no(site, PC, "집힌 채")
    site.conn.execute("DELETE FROM merge_request")
    site.conn.commit()
    see = repohome._ready

    def late(c, pc, name, push=False):
        if not push:
            _row(site, "running")                       # 적기 바로 앞에 집었다
        return see(c, pc, name, push)
    site.spec["push"] = {"how": "direct"}
    git(site.far, "remote", "add", "origin", str(site.hub))
    monkeypatch.setattr(repohome, "_ready", late)
    _no(site, PC, "집힌 채")


def test_a_running_gate_is_said_as_running_not_as_left_over(site):
    """도는 게이트의 행도 「집힌 채」다. 잠금이 잡혀 있으면 돌고 있다고 말한다."""
    _row(site, "running")
    with contextlib.closing(merge_worker.acquire_lock("edge")):
        said = _no(site, PC, "머지가 돌고 있다")
        assert "집힌 채" not in said
        got = repohome.show(site.conn, "edge")["stuck"]
        assert "머지가 돌고 있다" in got[0] and "집힌 채" in got[-1], got


def test_a_lost_lock_writes_nothing(site, monkeypatch):
    """옛 집의 창구가 죽으면 잠금도 풀린다. 적기 앞에 물어보고 안다."""
    repos.set_home(site.conn, "edge", PC)
    see, seen = repohome._see, []

    def cut(c, pc, name, push=False):
        got = see(c, pc, name, push)
        seen.append(pc)
        if seen.count(PC) == 2:                         # 잠금을 쥔 뒤의 마지막 보기
            os.kill(farside.ask(PC, "ping", {}, timeout=20)[0]["pid"], 9)
        return got
    monkeypatch.setattr(repohome, "_see", cut)
    _no(site, "hub1", "잠금을 놓쳤다")


# ── 새 집의 채비 ────────────────────────────────────────────────────────────

def _dirty(site):
    (site.far / "a").write_text("고치다")


def _elsewhere(site):
    git(site.far, "checkout", "-q", "-b", "x")


def _no_base(site):
    git(site.far, "branch", "-m", "main", "x")


def _half(site):
    (site.far / ".git" / "MERGE_HEAD").write_text("x")


def _ahead(site):
    commit(site.far, "여기만")


def _gone(site):
    site.far.rename(site.root / "옮김")


def _cut(site):
    os.unlink(site.root / "run" / "far" / "w1.sock")


@pytest.mark.parametrize("break_it, words", [
    (_dirty, ["커밋 안 한 것"]), (_elsewhere, ["x 에 서 있다", "main 브랜치로"]), (_no_base, ["기준 브랜치 main 가 없다", "pc repo edge w1"]),
    (_half, ["git 작업이 안 끝났다"]), (_ahead, ["집에 없는 커밋이 1개"]), (_gone, ["저장소 edge 가 없다", "pc repo edge w1"]), (_cut, ["닿지 않는다"])])
def test_a_pc_that_is_not_ready_is_refused_in_words(site, break_it, words):
    break_it(site)
    _no(site, PC, "w1", *words)


def test_a_hub_that_is_not_ready_is_refused_too(site):
    repos.set_home(site.conn, "edge", PC)
    (site.hub / "a").write_text("고치다")
    _no(site, "hub1", "hub1", "커밋 안 한 것")


def test_a_repo_that_pushes_needs_a_login_there(site):
    """원격에는 미는 시늉만 한다."""
    site.spec["push"] = {"how": "direct"}
    _no(site, PC, "w1", "원격 origin 이 없다", "gh auth login")
    git(site.far, "remote", "add", "origin", "file:///no/where")
    _no(site, PC, "push 할 수 없다")
    bare = site.root / "o.git"
    git(site.root, "clone", "-q", "--bare", str(site.far), str(bare))
    git(site.far, "remote", "set-url", "origin", str(bare))
    was = site.refs(repo=bare)
    assert repohome.handle_api({"repo": "edge", "pc": PC})[0] == 200 and site.refs(repo=bare) == was


def test_the_reason_never_carries_the_password_in_the_url(site):
    git(site.far, "remote", "add", "origin", "https://me" + ":" + "비밀" + "@127.0.0.1:1/x.git")
    why = farside.ask(PC, "home", {"repo": "edge", "push": True}, timeout=20)[0]["login"]
    assert why and "비밀" not in why


# ── 옮길 수 없는 것 ─────────────────────────────────────────────────────────

def test_what_can_never_move(site, monkeypatch):
    _no(site, "nope", "그런 PC 가 없다: nope")
    _no(site, "runner", "세션을 안 돌려 집이 못 된다")
    site.spec["deploy"] = {"cmd": ["x"]}
    _no(site, PC, "배포 명령이 도는 저장소")
    del site.spec["deploy"]
    site.spec["push"] = {"how": "batch", "job": "x"}
    _no(site, PC, "배치 세션이 push 하는 저장소라")
    site.spec["push"] = {"how": "direct"}
    monkeypatch.setattr(config, "SELF_REPO", ("edge", ""), raising=False)
    _no(site, PC, "관제소 저장소라")
    code, got = repohome.handle_api({"repo": "none", "pc": PC})
    assert code == 400 and "등록되지 않은 저장소다: none" in got["error"]
    repos.set_enabled(site.conn, "edge", False)
    _no(site, PC, "꺼진 저장소")


def test_a_deploying_repo_can_still_come_back(site):
    """집이 간 뒤에 선언이 바뀌었다."""
    repos.set_home(site.conn, "edge", PC)
    site.slim("")
    site.spec["deploy"] = {"cmd": ["x"]}
    assert repohome.handle_api({"repo": "edge", "pc": "hub1"})[0] == 200 and _home(site) == ""


# ── 보기 ────────────────────────────────────────────────────────────────────

def test_show_says_where_and_why_it_stays(site):
    show = lambda: repohome.handle_api({"repo": "edge"})  # noqa: E731
    assert show() == (200, {"home": "hub1", "hub": True, "reach": "", "stuck": []})
    repos.set_home(site.conn, "edge", PC)
    _row(site, "running")
    with _far_lock(site):
        got = show()[1]
    assert (got["home"], got["hub"], got["reach"]) == (PC, False, "") and len(got["stuck"]) == 2
    _cut(site)
    got = show()[1]
    assert got["reach"] and "w1 에 닿지 않는다" in got["stuck"][-1]


def test_show_tells_a_pc_it_reached_but_could_not_read_from_a_joined_one(site, monkeypatch):
    repos.set_home(site.conn, "edge", PC)

    def gone(*_a, **_k):
        raise farside.Gone("저장소가 없다")
    monkeypatch.setattr(repohome, "_at", gone)
    got = repohome.handle_api({"repo": "edge"})[1]
    assert got["reach"] == "" and got["unseen"] == "저장소가 없다"


def test_the_window_refuses_odd_cells(site):
    for bad in ({"repo": "edge", "push": 1}, {"repo": "edge", "hold": "yes"}, {"repo": "../x"}, {"repo": 3}):
        with pytest.raises(farside.Failed) as e:
            farside.ask(PC, "home", bad, timeout=20)
        assert e.value.code == "refused"


@pytest.fixture
def cli(monkeypatch):
    loader = importlib.machinery.SourceFileLoader("pc_cli_home", os.path.join(WD, "bin", "pc"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("pc_cli_home", loader))
    loader.exec_module(mod)
    monkeypatch.setattr(mod.config, "cli_token", lambda: ("t", "http://127.0.0.1:1"))
    mod.asked, mod.answer = [], (200, {})
    monkeypatch.setattr(mod, "call", lambda action, form, src, timeout=30: mod.asked.append((action, form)) or mod.answer)
    return mod


def test_the_command_prints_the_home_and_the_change(cli, capsys):
    cli.answer = 200, {"home": "w1", "hub": False, "reach": "끊겼다", "stuck": ["ㄱ", "ㄴ"]}
    assert cli.main(["pc", "home", "edge"]) == 0
    assert capsys.readouterr().out.splitlines() == ["edge 의 집: w1 — 안 닿는다(끊겼다)", "  지금은 못 옮긴다: ㄱ", "  지금은 못 옮긴다: ㄴ"]
    cli.answer = 200, {"home": "w1", "hub": False, "reach": "", "unseen": "저장소가 없다", "stuck": ["ㄱ"]}
    assert cli.main(["pc", "home", "edge"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "edge 의 집: w1 — 닿았지만 못 봤다(저장소가 없다)"
    cli.answer = 200, {"text": "바꿨다"}
    assert cli.main(["pc", "home", "edge", "w1"]) == 0 and capsys.readouterr().out == "바꿨다\n"
    cli.answer = 400, {"error": "ㄷ"}
    assert cli.main(["pc", "home", "edge", "w1"]) == 1 and capsys.readouterr().err == "거절: ㄷ\n"
    cli.answer = None, {"error": "못 닿았다"}
    assert cli.main(["pc", "home", "edge", "w1"]) == 2 and "옮겼는지 모른다" in capsys.readouterr().err
    assert cli.asked == [("home", {"repo": "edge"})] * 2 + [("home", {"repo": "edge", "pc": "w1"})] * 3


def test_the_console_answers_the_command(site):
    assert pcs.handle_api("home", {"repo": ["edge"]}, "", now=0)[1]["home"] == "hub1"
