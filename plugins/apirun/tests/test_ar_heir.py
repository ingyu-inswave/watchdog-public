"""이어달리기의 구동기 몫(`ar_driver.start(heir=)`, 이슈 #20643) — 진짜 감독과 진짜 git 에 가짜 OpenCode 를 물린다.

옛 상자의 일은 시험이 그 클론에 직접 커밋해 흉내 낸다. 상자 안에서 커밋하고 넘기는 것까지는 `probe.py` 가 실물로 본다."""
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

import ar_helpers  # noqa: E402
from ar_helpers import until  # noqa: E402

import ar_box  # noqa: E402
import ar_driver  # noqa: E402
import ar_state  # noqa: E402
import ar_super  # noqa: E402
import defaults  # noqa: E402
import driver  # noqa: E402
import tracker  # noqa: E402

pytestmark = pytest.mark.skipif(bool(ar_box.why_not()), reason=f"상자를 못 쓰는 머신 — {ar_box.why_not()}")
NOTE = "# HANDOFF — 이을 일\n"


def git(cwd, *a):
    env = {"PATH": os.environ["PATH"], "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x.example", *a], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def api(monkeypatch, tmp_path):
    monkeypatch.setattr(ar_box, "scope", lambda *a: [])
    yield ar_helpers.api_driver(monkeypatch, tmp_path, real_fetch=True)
    ar_helpers.reap()


@pytest.fixture
def repo(tmp_path):
    d = tmp_path / "home" / "proj"
    d.mkdir(parents=True)
    git(d, "init", "-q", "-b", "main")
    (d / "a.txt").write_text("one\n")
    git(d, "add", ".")
    git(d, "commit", "-qm", "처음")
    return d


def begin(d, repo, **kw):
    got = d.start("안녕", "i1x1", **{"cwd": str(repo), "skip_perms": True, **kw})
    assert got.rc == 0, got.out
    until(lambda: d.session_row(got.id8)["status"] == "idle")
    return ar_state.sid_of(got.id8)


def work(sid):
    return ar_box.load(sid).work


def commit(sid, branch="feat"):
    w = work(sid)
    git(w, "checkout", "-q", "-B", branch)
    git(w, "commit", "-q", "--allow-empty", "-m", "한 일")
    return git(w, "rev-parse", "HEAD")


def relay(d, old, branch, head, **kw):
    return d.start("이어서", "i1x2", cwd="/nowhere", model="lab/small", skip_perms=False, heir=(old[:8], branch, head, NOTE), **kw)


def refused(d, old, got, why):
    """거절이면 까닭을 말하고, 옛 세션은 살아 있고, 새 상자와 세션 파일이 없다."""
    assert got.rc != 0 and got.id8 == "" and why in got.out, got.out
    assert [r["sid"] for r in d.live()] == [old] and ar_state.sids() == [old]
    assert os.listdir(os.path.dirname(os.path.dirname(work(old)))) == [old]


def test_heir_takes_the_branch_and_the_old_sessions_choices(api, repo):
    old = begin(api, repo, model="lab/big", effort="high", perm_mode="acceptEdits")
    head = commit(old)
    got = relay(api, old, "feat", head, effort="low")
    assert got.rc == 0, got.out
    new = ar_state.sid_of(got.id8)
    s, was = ar_state.read(new), ar_state.read(old)
    assert {k: s[k] for k in ("model", "effort", "perm_mode", "skip_perms", "cwd", "once")} == {
        "model": "lab/big", "effort": "high", "perm_mode": "acceptEdits", "skip_perms": True, "cwd": was["cwd"], "once": False}
    assert git(work(new), "symbolic-ref", "HEAD") == "refs/heads/feat" and git(work(new), "rev-parse", "HEAD") == head
    with open(os.path.join(work(new), "HANDOFF.md"), encoding="utf-8") as f:
        assert f.read() == NOTE
    assert ar_state.alive(was) and s["heir_of"] == [old, "feat", head]
    assert {r["bg"]: (r["heir_of"], r["heir_head"]) for r in api.live()} == {old[:8]: ("", ""), got.id8: (old[:8], head)}
    with open(os.path.join(ar_box.load(new).run, "name"), encoding="utf-8") as f:
        assert f.read() == s["name"]


def test_heir_gets_the_old_proof_of_the_issue_the_console_names(api, repo):
    """이슈 번호는 상자가 아니라 관제소가 지은 발사 번호(`i1x2`)에서 온다. 못 옮긴 것이 있으면 이어받은 세션의 첫 글이 그렇게 말한다."""
    old = begin(api, repo)
    head, top = commit(old), os.path.join(ar_box.load(old).home, ".cache", "session-proof")
    for name in ("1-feat", "2-feat"):
        os.makedirs(os.path.join(top, name, "before"))
        with open(os.path.join(top, name, "before", "1.txt"), "w") as f:
            f.write(name)

    def brought(got):
        assert got.rc == 0, got.out
        sid = ar_state.sid_of(got.id8)
        at = os.path.join(ar_box.load(sid).home, ".cache", "session-proof")
        until(lambda: api.session_row(got.id8)["status"] == "idle")
        with open(ar_state.record_path(ar_state.read(sid)), encoding="utf-8") as f:
            said = "앞 상자의 증거 가운데 못 옮긴 것이 있다" in f.read()
        api.stop(got.id8)
        return sorted(os.listdir(at)) if os.path.isdir(at) else [], said

    assert brought(relay(api, old, "feat", head)) == (["1-feat"], False)
    os.symlink("/etc/passwd", os.path.join(top, "1-feat", "after"))
    assert brought(relay(api, old, "feat", head)) == (["1-feat"], True)
    assert brought(api.start("이어서", "probe-heir", cwd="/nowhere", heir=(old[:8], "feat", head, NOTE))) == ([], False)


def test_asking_again_gives_the_session_already_there(api, repo):
    old = begin(api, repo)
    head = commit(old)
    first, again = relay(api, old, "feat", head), relay(api, old, "feat", head)
    assert first.rc == again.rc == 0 and first.id8 == again.id8 and len(api.live()) == 2
    later = relay(api, old, "other", commit(old, "other"))              # 옛 세션이 더 커밋하고 다시 불러도 하나다
    assert later.rc == 0 and later.id8 == first.id8 and len(api.live()) == 2
    api.stop(first.id8)                 # 이어받은 세션이 끝났으면 다시 띄운다
    third = relay(api, old, "feat", head)
    assert third.rc == 0 and third.id8 != first.id8


def test_a_session_file_without_the_cell_is_no_heir(api, repo):
    """옛 판이 쓴 세션 파일이다. 행이 깨지지 않고, 이어받은 것으로 읽히지 않는다."""
    old = begin(api, repo)
    with ar_state.edit(old) as s:
        del s["heir_of"]
    row, = api.live()
    assert (row["heir_of"], row["heir_head"]) == ("", "")
    assert relay(api, old, "feat", commit(old)).rc == 0 and len(api.live()) == 2


def test_old_supervisor_brings_the_branch_while_its_turn_runs(api, repo, monkeypatch):
    """`handoff-relay` 를 돌리는 셸이 곧 도는 턴이다. 턴의 차례(`gate`)를 기다리면 서로 기다린다."""
    old = begin(api, repo)
    head = commit(old)
    api.send(ar_state.sock_path(old), "SLOW")
    until(lambda: api.session_row(old[:8])["status"] == "busy")
    assert ar_driver._ask(old, "fetch", 20, branch="feat") == (True, "가져왔다")
    assert api.session_row(old[:8])["status"] == "busy"
    assert git(repo, "rev-parse", f"api/{old[:8]}/feat") == head


def test_refusals_leave_the_old_session_and_nothing_else(api, repo, monkeypatch):
    old = begin(api, repo)
    base = git(repo, "rev-parse", "HEAD")
    head = commit(old)
    refused(api, old, relay(api, old, "feat", base[::-1]), "상자가 말한 커밋은")
    refused(api, old, relay(api, old, "feat", base), "상자가 말한 커밋은")       # 가져온 자리와 다른, 있는 커밋
    refused(api, old, relay(api, old, "nope", head[::-1]), "이 없다")
    refused(api, old, relay(api, old, "../feat", head), "꼴이 아니다")
    # 사람이 그 브랜치를 고쳤고 상자도 나아갔다 — 못 가져온 까닭이 그대로 온다
    git(repo, "checkout", "-q", f"api/{old[:8]}/feat")
    git(repo, "commit", "-q", "--allow-empty", "-m", "사람")
    git(repo, "checkout", "-q", "main")
    refused(api, old, relay(api, old, "feat", commit(old)), "상자 밖에서 고친 브랜치라 덮지 않았다")
    assert relay(api, old, "main", base).rc == 0            # 다른 브랜치가 걸린 것은 상관없다


def test_failed_boot_of_the_heir_leaves_the_old_session(api, repo, monkeypatch):
    old = begin(api, repo)
    head = commit(old)
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, boot_fail=True)
    refused(api, old, relay(api, old, "feat", head), "상자가 뜨다 끝났다")


def test_time_runs_out_before_the_caller_gives_up(api, repo, monkeypatch):
    """부른 상자는 120초를 기다린다. 가져오기와 클론에 30초씩 들어도 상자를 띄울 시간이 남고, 안 남으면 클론을 그친다."""
    assert ar_driver.HEIR_SEC - 60 >= ar_driver.HEIR_BOOT_LEAST and ar_driver.HEIR_SEC < 120
    old = begin(api, repo)
    head = commit(old)
    seen = []
    real = ar_driver._spawn
    monkeypatch.setattr(ar_driver, "_spawn", lambda *a: seen.append(a[3:]) or real(*a))
    first = relay(api, old, "feat", head)
    assert first.rc == 0 and 0 < seen[0][0] < ar_driver.HEIR_SEC
    api.stop(first.id8)
    monkeypatch.setattr(ar_driver, "HEIR_SEC", ar_driver.HEIR_BOOT_LEAST)
    got = relay(api, old, "feat", commit(old))
    assert got.rc and "시간이 다 됐다" in got.out and len(api.live()) == 1


def test_an_ended_or_unknown_session_has_no_heir(api, repo):
    old = begin(api, repo)
    head = commit(old)
    api.stop(old[:8])
    for x, why in ((old, "끝났다"), ("ffffffff" + old[8:], "모르는 세션")):
        got = relay(api, x, "feat", head)
        assert got.rc and why in got.out
    assert api.live() == []


def test_a_saved_handoff_does_not_hold_the_box_forever(api, repo, monkeypatch):
    """인계문을 저장만 하고 끝난 세션이다. 가져온 것이면 때가 되어 치우고, 못 가져온 것이면 까닭을 적고 둔다."""
    done, held = begin(api, repo), begin(api, repo)
    commit(done)
    note = git(work(done), "commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", "[#1] 인계: x")
    git(work(done), "update-ref", "refs/handoff/feat", note)
    with open(os.path.join(work(held), "only.txt"), "w") as f:
        f.write("상자에만 있는 글")
    git(work(held), "update-ref", "refs/handoff/feat", git(work(held), "hash-object", "-w", "only.txt"))
    os.unlink(os.path.join(work(held), "only.txt"))
    for sid in (done, held):
        assert api.stop(sid[:8])[0]
        with ar_state.edit(sid) as s:
            s["status_at"] = 0
    ar_super.sweep()
    assert not ar_box.exists(done) and git(repo, "rev-parse", f"refs/handoff/api/{done[:8]}/feat") == note
    assert ar_box.exists(held) and "refs/handoff/feat" in ar_state.read(held)["kept"]


# ---------------------------------------------- 맥락 선과 이어달리기

@pytest.fixture
def lined(api, tmp_path, monkeypatch):
    """선이 500 토큰인 관제소. 새 세션은 뜨기 전에 이슈에 붙어 있어 첫 답부터 `handoff-relay` 를 권할 수 있다."""
    (tmp_path / "site.toml").write_text(ar_helpers.SITE + "context = 1000\n", encoding="utf-8")
    monkeypatch.setattr(ar_driver.ar_conf, "SESSION_MIN", 0)            # 선을 작게 잡으려고 맥락을 줄였다
    ar_helpers.set_knobs(monkeypatch, real_fetch=True, step=0.6)         # 말은 도는 턴에만 넣는다. 바쁜 머신의 감독도 도는 턴을 볼 만큼 끈다(0.1초면 부하 때 놓친다)
    conn = tracker.connect()
    defaults.put(conn, "launch.ctx_max", "50")
    defaults.put(conn, "driver.on", "api")
    iid = tracker.create(conn, "이을 일", size="M")
    conn.commit()
    real = driver.new_sid

    def new_sid():
        sid = real()
        tracker.attach_session(conn, iid, sid[:8], {"sid": "", "name": "x", "started": ""})
        conn.commit()
        return sid
    monkeypatch.setattr(driver, "new_sid", new_sid)
    yield api
    conn.close()


def told(sid):
    """맥락이 선을 넘었다고 감독이 한 말들 — 넘기라는 말이면 "relay", 마무리하라는 말이면 "wrap"."""
    from test_ar_super import heard

    def look():
        try:
            return [heard(sid)]
        except ValueError:                  # 턴 끝에 브랜치를 가져오는 git 이 상자와 나란히 감독의 자식으로 서 있다
            return None
    said = [text for kind, text in until(look)[0] if kind == "ctx"]
    assert all(("`handoff-relay`" in t) != ("wrap up" in t) for t in said)
    return ["relay" if "`handoff-relay`" in t else "wrap" for t in said]


def say(d, sid, text):
    d.send(ar_state.sock_path(sid), text)               # 돌아왔으면 행은 이미 `busy` 다
    until(lambda: d.session_row(sid[:8])["status"] == "idle")


def next_of(d, old, text):
    got = d.start(text, "i1x2", cwd="/nowhere", model="lab/small", skip_perms=False, heir=(old[:8], "feat", commit(old), NOTE))
    assert got.rc == 0, got.out
    until(lambda: d.session_row(got.id8)["status"] == "idle")
    return ar_state.sid_of(got.id8)


def test_a_relay_chain_stops_when_the_heir_starts_over_the_line(lined, repo):
    """첫 글과 인계문만으로 선을 넘은 세션에 또 넘기라고 하면 다음 세션도 같다. 하라는 대로 넘기는 세션들로 사슬이 멎는 것을 본다."""
    sid, heard_by = begin(lined, repo), []
    say(lined, sid, "TOK 600 SHELL")
    while told(sid) == ["relay"] and len(heard_by) < 5:
        heard_by.append("relay")
        # 둘째는 선 밑에서 시작해 일하다 넘는다. 셋째부터는 첫 답부터 넘어 있다
        sid = next_of(lined, sid, "TOK 100 SHELL" if len(heard_by) == 1 else "TOK 600 SHELL")
        if len(heard_by) == 1:
            assert told(sid) == []
            say(lined, sid, "TOK 600 SHELL")
    assert heard_by == ["relay", "relay"] and told(sid) == ["wrap"]
    say(lined, sid, "TOK 700 SHELL")                                    # 뒤로도 넘기라고 듣지 않는다
    assert told(sid) == ["wrap"]
    lined.stop(sid[:8])
    assert lined.resume(sid, "TOK 700 SHELL", "")[0]                   # 이어 띄운 감독도 같다
    until(lambda: lined.session_row(sid[:8])["status"] == "idle")
    assert told(sid) == ["wrap"]
    say(lined, sid, "TOK 100 SHELL")                                    # 크기가 선 밑으로 내려갔다 다시 넘으면 새 일이 있었다
    say(lined, sid, "TOK 600 SHELL")
    assert told(sid) == ["wrap", "relay"]
