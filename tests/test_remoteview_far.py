"""집이 작업자 PC 인 저장소의 원격 보기(이슈 #20676 판 5) — 폴더가 그 PC 에만 서고, 걸음마다 부탁 하나이고, 화면은 부탁을 안 보내며, 했는지 모르면 다시 하지 않나.

그 PC 의 몸통은 제 홈과 상태 뿌리를 가진 다른 프로세스에서 진짜 `errand.TABLE` 을 지난다. 다리만 시험이 갈음한다."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time

import pytest

import helpers
import errand
import fetchstate
import remoteview
from test_decpanel_js import PW, needs_browser

git = helpers.git
KEY, ROOT = "edge", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = """import sys, json; sys.path.insert(0, %r); import errand
a = json.load(sys.stdin); e = errand.TABLE["remote_view"]; e.check(a)
print("\\n" + json.dumps(errand._outcome(e, a)))""" % ROOT


class Far:
    """작업자 PC. `cut` 이 다리를 끊는 자리다 — `sent` 는 안 나르고, `answer` 는 나르고 답을 버린다."""

    def __init__(self, top, repo):
        self.repo, self.asked, self.cut, self.book = repo, [], "", {}
        s = top / "s"
        (s / "run").mkdir(parents=True)
        (s / "owner.json").write_text(json.dumps({"here": False, "gen": 1, "owner": "hub"}))
        (s / "run/pc-name").write_text("w1")
        with sqlite3.connect(s / "tracker.db") as conn:
            conn.executescript("CREATE TABLE repo(key TEXT, label TEXT, github TEXT, base TEXT, home TEXT, enabled INTEGER);"
                               "CREATE TABLE executor_repo(executor_id TEXT, repo_key TEXT, local_path TEXT, manifest_ok INTEGER, manifest_text TEXT,"
                               " manifest_error TEXT);")
            conn.execute("INSERT INTO repo VALUES (?, '', '', 'develop', 'w1', 1)", (KEY,))
            conn.execute("INSERT INTO executor_repo VALUES ('local', ?, ?, 0, '', '')", (KEY, str(repo)))
        conn.close()
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG", "PYTEST"))}, "HOME": str(top), "WATCHDOG_HOME": str(s),
                    "WATCHDOG_PLUGIN_PATH": "", "WATCHDOG_PLUGINS": ""}

    def call(self, pc, name, args, *, id="", timeout=None):
        assert (pc, name) == ("w1", "remote_view")
        self.asked.append(args["act"])
        if self.cut == "away":
            raise errand.Refused("away", "w1: 지금 닿지 않아 보내지 않았다")
        if self.cut == "sent":
            raise errand.Unsure(name, 120, "w1: 보낸 뒤에 끊겼다. 됐는지 모른다")
        if self.cut == "die" and args["act"] == "switch":
            return self.die(name, args, id)
        p = subprocess.run([sys.executable, "-c", BODY], input=json.dumps(args), env=self.env, capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        state, got = json.loads(p.stdout.splitlines()[-1])
        self.book[id] = state, got
        if self.cut == "answer" and args["act"] != "look":
            raise errand.Unsure(name, 120, "w1: 120초 안에 답하지 않았다. 됐는지 모른다")
        if state == "refused":
            raise errand.Refused(got["code"], got["reason"])
        if state == "failed":
            raise errand.Unsure(name, 120, got["reason"])
        return got

    def die(self, name, args, id):
        """git 이 도는 중에 부탁의 자식이 죽었다. 그 git 은 `go` 가 설 때까지 돈다."""
        p = subprocess.Popen([sys.executable, "-c", BODY], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, env=self.env)
        p.stdin.write(json.dumps(args).encode())
        p.stdin.close()
        until(self.on.exists)
        p.kill()
        p.wait()
        self.book[id] = "started", {}
        raise errand.Unsure(name, 120, "w1: 자식이 바뀌었다")

    def slow(self, folder, words, do):
        """그 PC 의 git 가운데 `words` 가 든 것이 `do` 를 먼저 한다."""
        folder.mkdir()
        f = folder / "git"
        f.write_text(f'#!/bin/bash\ncase "$*" in *"{words}"*) {do};; esac\nexec {shutil.which("git")} "$@"\n')
        f.chmod(0o755)
        self.env["PATH"] = f"{folder}:{os.environ['PATH']}"

    def what(self, pc, id):
        if self.cut == "sent":
            raise errand.Unsure("what", 5, "w1: 닿지 않는다")
        return self.book.get(id, ("none", {}))


def until(ok, sec=20):
    end = time.monotonic() + sec
    while not ok():
        assert time.monotonic() < end
        time.sleep(.02)


@pytest.fixture
def far(tmp_path, monkeypatch):
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, KEY, str(p.mine))
    remoteview.config.MERGE_REPOS[KEY]["home"] = "w1"
    there = tmp_path / "w1" / "edge"
    there.parent.mkdir()
    git(tmp_path, "clone", "-q", git(p.mine, "remote", "get-url", "origin"), str(there))
    w = Far(tmp_path / "w1", there)
    w.pair = p
    monkeypatch.setattr(errand, "call", w.call)
    monkeypatch.setattr(errand, "ask_what", w.what)
    monkeypatch.setattr(remoteview, "_spawn", lambda fn: fn())
    monkeypatch.setattr(remoteview, "WAIT_SEC", 0)
    monkeypatch.setattr(remoteview, "CUT_SEC", 0.05)
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: None)
    monkeypatch.setattr(fetchstate, "fetch_now", lambda keys: [git(r, "fetch", "-q", "origin") for r in (p.mine, there)])
    monkeypatch.setattr(remoteview.codeopen, "local_base", lambda: "http://code.example")
    return w


def job():
    return remoteview.load(KEY)["last_job"]


def two(w):
    a = helpers.mate_push(w.pair, "for-a", {"a.txt": "a1\n"}, "a 올림")
    b = helpers.mate_push(w.pair, "for-b", {"b.txt": "b1\n"}, "b 올림", start="origin/develop")
    for r in (w.pair.mine, w.repo):
        git(r, "fetch", "-q", "origin")
    return a, b


def view(w):
    return w.repo / ".worktrees" / f"remote-view-{KEY}"


def test_the_view_is_made_and_switched_at_the_home_only(far):
    a, b = two(far)
    n, _msg = remoteview.start_switch(KEY, "for-a", "", "/o")
    assert job()["state"] == "done", job()["err"]
    assert git(view(far), "rev-parse", "HEAD") == a and not (far.pair.mine / ".worktrees").exists()
    assert far.asked == ["look", "make"]
    (view(far) / "a.txt").write_text("고침\n")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    assert job()["state"] == "wait_confirm" and job()["dirty"] == ["a.txt"]
    remoteview.go(KEY, n, True)
    assert job()["state"] == "done" and git(view(far), "rev-parse", "HEAD") == b
    (k,) = remoteview.keeps(KEY)
    assert (k.n, k.base, k.branch, k.files) == (1, a, "origin/for-a", ["a.txt"]) and remoteview.load(KEY)["next_keep"] == 2
    remoteview.start_restore(KEY, 1, "branch", "/o")
    remoteview.go(KEY, job()["no"], False)
    assert job()["state"] == "done" and (view(far) / "a.txt").read_text() == "고침\n" and remoteview.keeps(KEY) == []
    assert not (far.pair.mine / ".worktrees").exists() and git(far.pair.mine, "for-each-ref", "refs/watchdog") == ""


def test_screens_ask_nothing_and_never_link_a_folder_of_another_pc(far):
    two(far)
    n, _msg = remoteview.start_switch(KEY, "for-a", "", "/o")
    sent = len(far.asked)
    vs = remoteview.view_state(KEY)
    assert vs["exists"] and vs["head_known"] and vs["path"] == str(view(far))
    _code, obj = remoteview.job_json(KEY, n)
    assert obj["next"] == "" and "w1" in obj["html"] and str(view(far)) in obj["html"] and "code-server" not in obj["html"]
    assert remoteview.render_progress(KEY, n)[0] == remoteview.render_stash(KEY)[0] == 200
    assert "href" not in remoteview.open_link(KEY, "btn") and "w1 의 원격 보기 바꾸기" in remoteview.switch_form(KEY, "origin/for-b", "", "/o", label="원격 보기 바꿔 열기")
    assert len(far.asked) == sent


def test_a_pc_that_is_away_changes_nothing_and_says_so(far):
    two(far)
    far.cut = "away"
    remoteview.start_switch(KEY, "for-a", "", "/o")
    assert job()["state"] == "failed" and "닿지 않아" in job()["err"] and far.asked == ["look"] and not view(far).exists()


def test_a_step_longer_than_the_errand_is_waited_for_and_not_sent_again(far):
    a, _b = two(far)
    far.cut = "answer"
    remoteview.start_switch(KEY, "for-a", "", "/o")
    assert job()["state"] == "done" and far.asked == ["look", "make"] and git(view(far), "rev-parse", "HEAD") == a


def test_a_step_nobody_can_ask_about_is_not_known_and_not_done_again(far, monkeypatch):
    two(far)
    remoteview.start_switch(KEY, "for-a", "", "/o")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    real = far.call

    def cut(pc, name, args, **kw):
        far.cut = "sent" if args["act"] == "switch" else ""
        return real(pc, name, args, **kw)
    monkeypatch.setattr(errand, "call", cut)
    remoteview.go(KEY, n, False)
    assert job()["state"] == "unknown" and far.asked.count("switch") == 1 and not remoteview.view_state(KEY)["head_known"]
    html = remoteview.job_json(KEY, n)[1]["html"]
    assert "저절로 다시 하지 않는다" in html and "w1" in html
    remoteview.start_switch(KEY, "for-b", "", "/o")                 # 다음 것은 그 PC 의 지금 자리부터 읽는다
    assert job()["state"] == "wait_confirm" and remoteview.head(KEY)


def test_git_saying_no_there_is_a_failure_with_its_own_line(far):
    two(far)
    remoteview.start_switch(KEY, "for-a", "", "/o")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    lock = view(far).parent.parent / ".git/worktrees" / f"remote-view-{KEY}" / "index.lock"
    lock.write_text("")
    remoteview.go(KEY, n, False)
    assert job()["state"] == "failed" and job()["why"] == "lock" and job()["lock"]["path"] == str(lock)
    assert "w1 의 터미널" in remoteview.job_json(KEY, n)[1]["html"]


@pytest.mark.parametrize("a", [{"act": "make"}, {"act": "look", "sha": "a" * 40}, {"act": "rm"}, {"act": "make", "sha": "--force"}, {"act": "drop", "n": 0}])
def test_the_home_checks_the_values_again(far, a):
    p = subprocess.run([sys.executable, "-c", BODY], input=json.dumps({"repo": KEY, **a}), env=far.env, capture_output=True, text=True)
    assert p.returncode or json.loads(p.stdout.splitlines()[-1])[0] == "refused"


def test_a_repository_of_this_pc_sends_nothing(far):
    remoteview.config.MERGE_REPOS[KEY]["home"] = ""
    a, _b = two(far)
    remoteview.start_switch(KEY, "for-a", "", "/o")
    assert job()["state"] == "done" and far.asked == [] and "pc" not in job() and "there" not in remoteview.load(KEY)
    assert git(far.pair.mine / ".worktrees" / f"remote-view-{KEY}", "rev-parse", "HEAD") == a


def shown(n=None):
    """진행 화면의 글."""
    return re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", remoteview.job_json(KEY, n or job()["no"])[1]["html"]))


def picked():
    """/o 의 원격 보기 줄의 글."""
    import codepick
    return re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", codepick._view_html(codepick._Remote(KEY), remoteview.view_state(KEY))))


@pytest.mark.parametrize("state,ends", [("run", "unknown"), ("wait_confirm", "cancelled")])
def test_a_console_that_restarts_in_the_middle_still_opens(far, state, ends):
    two(far)
    n, _msg = remoteview.start_switch(KEY, "for-a", "", "/o")
    st = remoteview.load(KEY)
    st["last_job"].update(state=state, boot="앞의 콘솔")
    remoteview.save(KEY, st)
    assert remoteview.job_json(KEY, n)[1]["state"] == ends == job()["state"] and "다시 켜" in job()["note"]
    assert remoteview.render_progress(KEY, n)[0] == remoteview.render_stash(KEY)[0] == 200 and remoteview.view_state(KEY)["job"] is None
    if state == "run":                                              # 적힌 자리는 하던 걸음 앞의 것이다
        assert "모름" in job()["note"] and remoteview.view_state(KEY)["unknown"]
    remoteview.start_switch(KEY, "for-b", "", "/o")
    assert job()["state"] == "wait_confirm"


def test_a_list_that_git_does_not_give_there_deletes_nothing(far, tmp_path):
    two(far)
    remoteview.start_switch(KEY, "for-a", "", "/o")
    (view(far) / "a.txt").write_text("고침\n")
    far.slow(tmp_path / "bin", "worktree list", "exit 1")
    far.asked.clear()
    remoteview.start_switch(KEY, "for-b", "", "/o")
    assert job()["state"] == "failed" and "목록을 못 읽어" in job()["err"] and far.asked == ["look"]
    assert (view(far) / "a.txt").read_text() == "고침\n" and "모른다" in shown() and "없음" not in shown()


@pytest.fixture
def second(far, tmp_path, monkeypatch):
    """둘째 작업자 — 원격 보기가 이미 서 있고 고친 파일이 있다."""
    a, _b = two(far)
    there = tmp_path / "w2" / "edge"
    there.parent.mkdir()
    git(tmp_path, "clone", "-q", git(far.pair.mine, "remote", "get-url", "origin"), str(there))
    w = Far(tmp_path / "w2", there)
    (tmp_path / "w2/s/run/pc-name").write_text("w2")
    with sqlite3.connect(tmp_path / "w2/s/tracker.db") as conn:
        conn.execute("UPDATE repo SET home = 'w2'")
    conn.close()
    git(there, "worktree", "add", "-q", "--detach", str(view(w)), a)
    (view(w) / "a.txt").write_text("고침\n")

    def call(pc, name, args, **kw):
        return Far.call(w if pc == "w2" else far, "w1", name, args, **kw)
    monkeypatch.setattr(errand, "call", call)
    return w


@pytest.mark.parametrize("home", ["w2", ""])
@pytest.mark.parametrize("when", ["fetch", "make"])
@pytest.mark.parametrize("cancel", [False, True])
def test_a_job_belongs_to_the_home_it_started_at(far, second, monkeypatch, when, cancel, home):
    real = errand.call

    def move():
        remoteview.config.MERGE_REPOS[KEY]["home"] = home
        if cancel:
            remoteview.cancel(KEY, job()["no"])

    def call(pc, name, args, **kw):
        got = real(pc, name, args, **kw)
        if args["act"] == when:
            move()
        return got
    monkeypatch.setattr(errand, "call", call)
    if when == "fetch":
        monkeypatch.setattr(fetchstate, "fetch_now", lambda keys: move())
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    assert second.asked == [] and (view(second) / "a.txt").read_text() == "고침\n" and "unmake" not in far.asked
    assert not (far.pair.mine / ".worktrees").exists() and remoteview.load(KEY)["cur"] is None
    assert job()["state"] == ("cancelled" if cancel else "failed")
    if not cancel:
        assert "집이 w1 에서" in job()["err"] and "바꿨다" not in shown(n)
    elif when == "make":
        assert "치우지 못했다" in job()["note"] and view(far).exists()


def test_a_confirm_answered_after_the_home_moved_does_nothing(far, second):
    remoteview.start_switch(KEY, "for-a", "", "/o")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    remoteview.config.MERGE_REPOS[KEY]["home"] = "w2"
    remoteview.go(KEY, n, True)
    assert job()["state"] == "failed" and "집이 w1 에서 w2 로" in job()["err"] and second.asked == [] and "switch" not in far.asked


@pytest.mark.parametrize("cancel", [False, True])
def test_a_view_somebody_else_made_is_not_ours_to_say_or_remove(far, monkeypatch, cancel):
    a, _b = two(far)

    def call(pc, name, args, **kw):
        if args["act"] == "make":
            git(far.repo, "worktree", "add", "-q", "--detach", str(view(far)), a)
            if cancel:
                remoteview.cancel(KEY, job()["no"])
        return far.call(pc, name, args, **kw)
    monkeypatch.setattr(errand, "call", call)
    remoteview.start_switch(KEY, "for-b", "", "/o")
    assert job()["state"] == ("cancelled" if cancel else "failed") and far.asked == ["look", "make"]
    assert git(view(far), "rev-parse", "HEAD") == a and "이미 서 있어" in job()["note" if cancel else "err"]


def test_a_make_that_lost_its_answer_after_a_cancel_is_not_said_to_be_removed(far, monkeypatch):
    two(far)

    def call(pc, name, args, **kw):
        if args["act"] == "make":
            remoteview.cancel(KEY, job()["no"])
            far.cut = "sent"
        return far.call(pc, name, args, **kw)
    monkeypatch.setattr(errand, "call", call)
    remoteview.start_switch(KEY, "for-a", "", "/o")
    assert job()["state"] == "cancelled" and "남았는지 모른다" in job()["note"] and "지운다" not in shown()


def test_not_known_is_never_said_as_none(far):
    two(far)
    far.cut = "away"
    remoteview.start_switch(KEY, "for-a", "", "/o")                 # 한 번도 못 물었다
    assert job()["state"] == "failed" and "지금 어떤지는 모른다" in shown()
    assert "있는지 모른다" in picked() and "아직 없음" not in picked()
    html = remoteview.render_stash(KEY)[1]
    assert "있는지 모른다" in html and "보관한 편집이 없다" not in html
    far.cut = ""
    remoteview.start_switch(KEY, "for-a", "", "/o")
    assert job()["state"] == "done" and "에 들은 것" in picked() and "보관한 편집이 없다" in remoteview.render_stash(KEY)[1]


def test_the_first_view_says_there_was_none_before_it(far):
    """새로 만든 원격 보기의 화면은 앞에 「없음」이 있었다고 한다 — 만들었다는 것이 곧 아는 것이다."""
    two(far)
    n, _msg = remoteview.start_switch(KEY, "for-a", "", "/o")
    assert job()["state"] == "done" and "원격 보기 없음" in shown(n), shown(n)


def test_a_lost_answer_leaves_not_known_until_the_next_one(far, monkeypatch):
    two(far)
    remoteview.start_switch(KEY, "for-a", "", "/o")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")

    def call(pc, name, args, **kw):
        far.cut = far.cut or ("sent" if args["act"] == "switch" else "")
        return far.call(pc, name, args, **kw)
    monkeypatch.setattr(errand, "call", call)
    remoteview.go(KEY, n, False)
    assert job()["state"] == "unknown" and remoteview._cur_label(KEY, remoteview.load(KEY)) == "모름"
    far.cut = "away"
    remoteview.start_switch(KEY, "for-b", "", "/o")
    assert job()["state"] == "failed" and "지금 어떤지는 모른다" in shown() and "없음" not in shown()


def test_keeps_of_the_old_home_are_not_said_to_be_gone(far, second):
    remoteview.start_switch(KEY, "for-a", "", "/o")
    (view(far) / "a.txt").write_text("고침\n")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    remoteview.go(KEY, n, True)
    remoteview.config.MERGE_REPOS[KEY]["home"] = "w2"
    html = remoteview.render_stash(KEY)[1]
    assert "w2 에 보관한 편집이 있는지 모른다" in html and "w1 에는 1묶음" in html and "있는지 모른다" in picked()


def test_a_step_whose_child_died_ends_when_its_git_does(far, tmp_path, monkeypatch):
    """남은 git 이 도는 동안은 도는 것이고, 끝나면 그 PC 의 지금 자리와 함께 「모른다」다."""
    _a, b = two(far)
    remoteview.start_switch(KEY, "for-a", "", "/o")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    far.on, go = tmp_path / "on", tmp_path / "go"
    far.slow(tmp_path / "bin", "checkout --detach", f"touch {far.on}; while [ ! -e {go} ]; do sleep .05; done")
    monkeypatch.setattr(remoteview, "LOOK_SEC", 0)
    monkeypatch.setattr(remoteview, "WAIT_SEC", .05)
    monkeypatch.setattr(remoteview, "CUT_SEC", 30)
    far.cut = "die"
    t = threading.Thread(target=remoteview.go, args=(KEY, n, False), daemon=True)
    t.start()
    until(lambda: far.asked.count("look") >= 6)                     # 앞의 둘은 두 작업이 본 것이다
    assert job()["state"] == "run"
    go.write_text("")
    t.join(20)
    assert not t.is_alive() and job()["state"] == "unknown" and "하다가 멈췄다" in job()["err"] and far.asked.count("switch") == 1
    assert git(view(far), "rev-parse", "HEAD") == b and b[:10] in job()["note"] and remoteview.head(KEY) == b


def test_a_press_while_edits_are_being_kept_hears_no_at_once(far, monkeypatch):
    two(far)
    remoteview.start_switch(KEY, "for-a", "", "/o")
    (view(far) / "a.txt").write_text("고침\n")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    on, go = threading.Event(), threading.Event()

    def call(pc, name, args, **kw):
        if args["act"] == "keep":
            on.set()
            assert go.wait(20)
        return far.call(pc, name, args, **kw)
    monkeypatch.setattr(errand, "call", call)
    t = threading.Thread(target=remoteview.go, args=(KEY, n, True), daemon=True)
    t.start()
    assert on.wait(20)
    got = []
    press = threading.Thread(target=lambda: got.append(remoteview.start_switch(KEY, "for-a", "", "/o")), daemon=True)
    press.start()
    press.join(5)
    heard = list(got)
    go.set()
    t.join(20)
    assert heard and got[0][0] == n and "이미 바꾸는 중" in got[0][1]
    assert job()["state"] == "done" and remoteview.load(KEY)["next_keep"] == 2


_JS = r"""
import { chromium } from '__PW__';
const [BASE, SHOTS, ...paths] = process.argv.slice(2), out = {};
const b = await chromium.launch();
for (const [n, how] of [['desk', { viewport: { width: 1280, height: 860 } }], ['phone', { viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true }]]) {
  const p = await (await b.newContext(how)).newPage();
  for (const at of paths) {
    const [name, url] = at.split('=', 2).length > 1 ? [at.slice(0, at.indexOf('=')), at.slice(at.indexOf('=') + 1)] : [at, at];
    await p.goto(BASE + url);
    const main = p.locator(name === 'pick' ? '.pkview' : '.rvjob').first();
    await main.waitFor({ state: 'attached', timeout: 8000 }).catch(async (e) => { throw new Error(url + ' ← ' + await p.locator('body').innerText()); });
    out[n + '-' + name] = { text: await main.innerText(), links: await main.locator('a').evaluateAll((as) => as.map((a) => a.getAttribute('href'))),
      wide: await p.evaluate(() => document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth) };
    if (SHOTS) await p.screenshot({ path: SHOTS + '/rv-' + n + '-' + name + '.png' });
  }
}
await b.close();
console.log(JSON.stringify(out));
"""


@needs_browser
def test_the_screens_say_where_the_folder_is(far, tmp_path, monkeypatch):
    monkeypatch.setattr(remoteview.config, "CODE_OPEN_REPOS", (str(far.pair.mine),))
    monkeypatch.setattr(remoteview.config, "CODE_SERVER_BASE", "http://code.example")
    monkeypatch.setattr(fetchstate, "kick", lambda *a, **k: None)
    two(far)
    n, _msg = remoteview.start_switch(KEY, "for-a", "", "/o")
    f = tmp_path / "rv.mjs"
    f.write_text(_JS.replace("__PW__", helpers.pw_stage_off(PW)), encoding="utf-8")

    def run(*paths):
        with helpers.LiveConsole() as con:
            p = subprocess.run(["node", str(f), con.base, os.environ.get("RV_SHOTS", ""), *paths], capture_output=True, text=True, timeout=100)
        assert p.returncode == 0, p.stderr[-2000:]
        return json.loads(p.stdout)
    got = run(f"done=/o/remote-view/{KEY}?job={n}", "pick=/o")
    n, _msg = remoteview.start_switch(KEY, "for-b", "", "/o")
    assert job()["state"] == "wait_confirm"
    got |= run(f"confirm=/o/remote-view/{KEY}?job={n}")
    for name, one in got.items():
        assert one["wide"] == 0 and "w1" in one["text"] and "code-server" not in one["text"], (name, one)
        assert not any((x or "").endswith(remoteview.slug(KEY)) for x in one["links"]), (name, one)


def half(w):
    """그 PC 에서 `worktree add` 가 잠금을 못 풀고 죽은 자리를 만든다."""
    a, _b = two(w)
    git(w.repo, "worktree", "add", "-q", "--detach", str(view(w)), a)
    (w.repo / ".git/worktrees" / f"remote-view-{KEY}" / "locked").write_text("initializing")
    return a


@pytest.mark.parametrize("broken", ["edit", "nogit"])
def test_a_folder_that_is_kept_there_is_said_with_its_pc(far, broken):
    half(far)
    (view(far) / "새것").write_text("새것\n")
    if broken == "nogit":
        (view(far) / ".git").unlink()
    remoteview.start_switch(KEY, "for-b", "", "/o")
    err = job()["err"]
    assert job()["state"] == "failed" and err.startswith("w1 에서") and str(view(far)) in err and "다시 누른다" in err
    assert (view(far) / "새것").exists()

