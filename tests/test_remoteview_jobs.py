"""원격 보기 바꾸기 진행 작업·새 주소·진행 화면(이슈 #1374 Task 5 — spec 5.2·5.10, 결정 10·11·12·13·14·15·18·19·41·63·
66~70·72·84·91·93·96·97, 11절 7 의 Minor 넷).

지키는 것. ① 이미 있는 원격 보기의 파일을 바꾸는 모든 입구는 파일을 바꾸기 전에 `wait_confirm` 에 서고, 멈추지 않는 것은
처음 만들기와 「바꾸지 않고 열기」(같은 브랜치·같은 sha·HEAD 가 `cur.sha`)뿐이다. ② 고친 파일이 있으면 보관하지 않은 채로는
바꾸지 않는다. ③ origin 못 닿음은 기다림이지 실패가 아니다. ④ 취소·겹침·재시작·실패의 상태 파일 칸. ⑤ POST → 303 → 진행
화면이고 진행 GET 은 작업을 만들지 않는다. ⑥ `rvjob.js` 는 `run` 동안만 읽고 끝나면 머문 뒤 `location.replace` 한다.
작업 스레드는 `_spawn` 을 즉시 실행으로 바꿔 차례대로 돌린다. 받기는 `fetchstate.fetch_now` 대역(진짜 `git fetch` 또는
네트워크 실패를 `fetchstate.fetch` 로 적는다)이다. 저장소는 임시 bare origin 과 복제본(결정 86)뿐이다.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
import console  # noqa: E402
import fetchstate  # noqa: E402
import helpers  # noqa: E402
import remoteview  # noqa: E402
import ui  # noqa: E402
from helpers import LiveConsole  # noqa: E402

git = helpers.git
KEY = "edge"
TOKEN = "rvjob-token"
NET_ERR = "fatal: unable to access 'https://x/': Could not resolve host: x"


def _rc(path, *args):
    p = subprocess.run(["git", "-C", path, *args], capture_output=True, text=True)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


class _Pair:
    def __init__(self, origin, mine, mate, net):
        self.origin, self.mine, self.mate, self.net = origin, mine, mate, net


@pytest.fixture
def pair(tmp_path, monkeypatch):
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, KEY, str(p.mine))
    (p.mine / ".gitignore").write_text("build/\n")
    git(p.mine, "add", ".gitignore")
    git(p.mine, "commit", "-q", "-m", "무시 목록")
    git(p.mine, "push", "-q", "origin", "develop")
    monkeypatch.setattr(remoteview, "_spawn", lambda fn: fn())
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: None)
    net = {"down": False, "calls": 0}

    def fake_fetch_now(keys):
        out = {}
        for k in keys:
            net["calls"] += 1
            path = config.merge_repo(k)["path"]
            runner = (lambda pth, *a: (128, NET_ERR)) if net["down"] else _rc
            fetchstate.fetch(k, path, runner)
            out[k] = fetchstate.state(k)["fetch_no"]
        return out
    monkeypatch.setattr(fetchstate, "fetch_now", fake_fetch_now)
    return _Pair(p.origin, p.mine, p.mate, net)


def _rv():
    return remoteview.path_for(KEY)


def _push(pair, branch, files, msg, **kw):
    """팀원이 올리고 내 쪽이 받는다 — 단추는 받아 둔 목록의 브랜치에만 선다."""
    import remotebranch
    sha = helpers.mate_push(pair, branch, files, msg, **kw)
    git(pair.mine, "fetch", "-q", "origin")
    remotebranch.invalidate()
    return sha


def _job(n=None):
    j = remoteview.load(KEY)["last_job"]
    assert j is not None
    if n is not None:
        assert j["no"] == n
    return j


def _create(pair, branch="for-a", files=None):
    """원격 보기를 처음 만들어 `origin/<branch>` 에 둔다 — 확인 없이 끝난다."""
    _push(pair, branch, files or {f"{branch}.txt": "1\n"}, f"{branch} 올림")
    n, msg = remoteview.start_switch(KEY, f"origin/{branch}", "", "/o")
    assert msg == "" and _job(n)["state"] == "done"
    return n


def _two(pair):
    _create(pair, "for-a", {"a.txt": "a1\na2\na3\n"})
    sha_b = _push(pair, "for-b", {"b.txt": "b1\n"}, "b 올림", start="origin/develop")
    return sha_b


def _refs(repo):
    out = git(repo, "for-each-ref", "--format=%(refname) %(objectname)")
    return sorted(line for line in out.splitlines()
                  if not line.startswith("refs/remotes/")
                  and not line.startswith(remoteview.KEEP_NS.format(key=KEY)))


# ── 처음 만들기·판정(결정 8·14·96·97) ───────────────────────────────────────

def test_first_create_has_no_confirm_and_ends_done(pair):
    sha = _push(pair, "for-a", {"a.txt": "1\n"}, "a")
    before = _refs(pair.mine)
    n, msg = remoteview.start_switch(KEY, "origin/for-a", sha, "/o")
    j = _job(n)
    assert msg == "" and j["state"] == "done" and j["result"] == sha
    names = [s["name"] for s in j["steps"]]
    assert names[:2] == ["origin 에서 받기", "바꿀지 판정"] and "원격 보기 만들기" in names
    assert "바꾸기 전 확인" not in names
    st = remoteview.load(KEY)
    assert st["cur"]["branch"] == "origin/for-a" and st["cur"]["sha"] == sha and st["prev"] is None
    assert remoteview.head(KEY) == sha
    assert _refs(pair.mine) == before, "로컬 브랜치·다른 ref 가 생기지 않는다"


@pytest.mark.parametrize("entry", ["row", "head", "file_head", "back", "same_branch_new_commit",
                                   "restore_branch", "restore_here_clean"])
def test_every_entry_on_existing_view_stops_at_wait_confirm(pair, entry):
    sha_b = _two(pair)
    head0 = remoteview.head(KEY)
    if entry in ("row", "head"):
        n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o" if entry == "row" else "/code/edge/x")
    elif entry == "file_head":
        n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/code/edge/x", path="b.txt")
    elif entry == "back":
        remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
        remoteview.go(KEY, _job()["no"], stash=False)
        head0 = remoteview.head(KEY)
        n, _m = remoteview.start_switch(KEY, "", "", "/o", kind="back")
    elif entry == "same_branch_new_commit":
        _push(pair, "for-a", {"a.txt": "a1\nA2\na3\n"}, "a 고침")
        n, _m = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    else:
        with open(os.path.join(_rv(), "a.txt"), "a") as f:
            f.write("내 편집\n")
        kn = remoteview.keep(KEY, "origin/for-a")
        n = remoteview.start_restore(KEY, kn, "branch" if entry == "restore_branch" else "here", "/o")
    j = _job(n)
    assert j["state"] == "wait_confirm", j
    assert remoteview.head(KEY) == head0, "파일을 바꾸기 전에 멈춘다"
    assert j["steps"][-1]["name"] == "바꾸기 전 확인" and j["steps"][-1]["state"] == "hold"
    code, page = remoteview.render_progress(KEY, n)
    assert code == 200 and "저장하지 않은 편집" in page and "버리기" not in page
    assert "그대로 열기" in page and "취소" in page


def test_other_branch_with_same_sha_still_confirms_then_moves_cur_prev(pair):
    _create(pair, "for-a")
    tip = git(pair.mine, "rev-parse", "origin/for-a")
    git(pair.mate, "push", "-q", "origin", f"{tip}:refs/heads/for-c")
    git(pair.mine, "fetch", "-q", "origin")
    import remotebranch
    remotebranch.invalidate()
    n, _m = remoteview.start_switch(KEY, "origin/for-c", tip, "/o")
    assert _job(n)["state"] == "wait_confirm"
    remoteview.go(KEY, n, stash=False)
    st = remoteview.load(KEY)
    assert _job(n)["state"] == "done"
    assert st["cur"]["branch"] == "origin/for-c" and st["cur"]["sha"] == tip
    assert st["prev"]["branch"] == "origin/for-a" and st["prev"]["sha"] == tip


def test_same_branch_same_sha_opens_without_switch(pair):
    _create(pair, "for-a")
    st0 = remoteview.load(KEY)
    n, _m = remoteview.start_switch(KEY, "origin/for-a", st0["cur"]["sha"], "/o")
    j = _job(n)
    assert j["state"] == "done" and "바꾸기 전 확인" not in [s["name"] for s in j["steps"]]
    st = remoteview.load(KEY)
    assert st["cur"] == st0["cur"] and st["prev"] == st0["prev"], "바꾸지 않고 열기는 cur·prev 를 안 옮긴다"


def test_same_branch_same_sha_with_unknown_head_still_confirms(pair):
    _create(pair, "for-a")
    base = git(pair.mine, "rev-parse", "origin/develop")
    git(_rv(), "checkout", "-q", "--detach", base)          # 사람이 셸에서 HEAD 를 옮겼다
    st = remoteview.load(KEY)
    n, _m = remoteview.start_switch(KEY, "origin/for-a", st["cur"]["sha"], "/o")
    assert _job(n)["state"] == "wait_confirm", "모르는 HEAD 를 그대로 열지 않는다(결정 97)"
    vs = remoteview.view_state(KEY)
    assert vs["head_known"] is False and vs["exists"] is True


# ── 고친 파일(결정 10·71) ───────────────────────────────────────────────────

def test_dirty_never_switches_without_keep_and_reconfirms_s3(pair):
    sha_b = _two(pair)
    head0 = remoteview.head(KEY)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    j = _job(n)
    assert j["state"] == "wait_confirm" and j["dirty"] == []
    with open(os.path.join(_rv(), "new.txt"), "w") as f:      # 확인을 기다리는 동안 저장했다
        f.write("새 파일\n")
    remoteview.go(KEY, n, stash=False)
    j = _job(n)
    assert j["state"] == "wait_confirm" and j["dirty"] == ["new.txt"]
    assert remoteview.head(KEY) == head0
    _c, page = remoteview.render_progress(KEY, n)
    assert "보관하고 for-b 로 바꾸기" in page and "고친 파일 1개" in page
    remoteview.go(KEY, n, stash=True)
    assert _job(n)["state"] == "done" and remoteview.head(KEY) == sha_b
    ks = remoteview.keeps(KEY)
    assert len(ks) == 1 and ks[0].files == ["new.txt"] and ks[0].branch == "origin/for-a"
    assert remoteview.load(KEY)["next_keep"] == 2, "keep 이 올린 next_keep 을 작업이 덮지 않는다"


def test_ignored_files_neither_counted_nor_kept_and_survive(pair):
    sha_b = _two(pair)
    os.makedirs(os.path.join(_rv(), "build"))
    with open(os.path.join(_rv(), "build", "out.bin"), "w") as f:
        f.write("산출물\n")
    with open(os.path.join(_rv(), "a.txt"), "a") as f:
        f.write("편집\n")
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    assert _job(n)["dirty"] == ["a.txt"]
    _c, page = remoteview.render_progress(KEY, n)
    assert "무시 목록" in page
    remoteview.go(KEY, n, stash=True)
    assert remoteview.keeps(KEY)[0].files == ["a.txt"]
    assert os.path.exists(os.path.join(_rv(), "build", "out.bin")), "무시 파일은 남는다"


# ── 받기(결정 16·18) ────────────────────────────────────────────────────────

def test_offline_waits_not_failure_and_resume_refetch_continue(pair):
    sha_b = _two(pair)
    pair.net["down"] = True
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    j = _job(n)
    assert j["state"] == "wait_offline"
    st = remoteview.load(KEY)
    assert st["last_failure"] is None
    _c, page = remoteview.render_progress(KEY, n)
    assert "origin 에 못 닿았다 — 아직 안 바꿨다" in page and "받아 둔 커밋으로 이어 가기" in page
    assert "다시 받아 보기" in page
    calls = pair.net["calls"]
    remoteview.refetch(KEY, n)
    assert pair.net["calls"] == calls + 1 and _job(n)["state"] == "wait_offline"
    remoteview.resume(KEY, n)
    assert pair.net["calls"] == calls + 1, "이어 가기는 받지 않는다"
    assert _job(n)["state"] == "wait_confirm"
    assert remoteview.view_state(KEY)["failure"] is None


def test_fetch_skipped_when_recent(pair, monkeypatch):
    sha_b = _two(pair)
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: 5.0)
    calls = pair.net["calls"]
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    assert pair.net["calls"] == calls and _job(n)["state"] == "wait_confirm"


# ── 취소(결정 41·69) ────────────────────────────────────────────────────────

def test_cancel_back_o_vs_changes_and_fetch_not_interrupted(pair, monkeypatch):
    sha_b = _two(pair)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o?q=b")
    assert remoteview.cancel(KEY, n) == "/o"
    j = _job(n)
    assert j["state"] == "cancelled"
    n2, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/code/edge/origin%2Ffor-b/changes")
    assert remoteview.cancel(KEY, n2) == f"/o/remote-view/{KEY}?job={n2}"
    _c, page = remoteview.render_progress(KEY, n2)
    assert "취소했다 — 원격 보기는 그대로 for-a 다" in page and "for-b 변경 화면으로" in page
    # 받는 동안 취소 — 받기는 끝까지 돌고(끊지 않는다) 작업만 그만둔다
    seen = {}

    def slow_fetch(keys):
        seen["cancel"] = remoteview.cancel(KEY, _job()["no"])
        seen["fetched"] = True
        return {k: 1 for k in keys}
    monkeypatch.setattr(fetchstate, "fetch_now", slow_fetch)
    n3, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    assert seen == {"cancel": "/o", "fetched": True}
    assert _job(n3)["state"] == "cancelled" and remoteview.head(KEY) != sha_b


def test_cancel_first_create_removes_half_made_worktree(pair, monkeypatch):
    _push(pair, "for-a", {"a.txt": "1\n"}, "a")
    real = remoteview.ensure

    def ensure_then_cancel(key, sha):
        real(key, sha)
        remoteview.cancel(key, _job()["no"])
    monkeypatch.setattr(remoteview, "ensure", ensure_then_cancel)
    n, _m = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    j = _job(n)
    assert j["state"] == "cancelled" and "지웠다" in j["note"]
    assert not remoteview.listed(KEY) and not os.path.exists(_rv())
    assert remoteview.load(KEY)["cur"] is None


def test_cancel_refused_after_file_switch_started(pair, monkeypatch):
    sha_b = _two(pair)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    real = remoteview.switch_files
    got = {}

    def switch_and_try_cancel(key, sha):
        with pytest.raises(remoteview.RemoteViewError) as e:
            remoteview.cancel(key, n)
        got["err"] = str(e.value)
        real(key, sha)
    monkeypatch.setattr(remoteview, "switch_files", switch_and_try_cancel)
    remoteview.go(KEY, n, stash=False)
    assert got["err"] == "바꾸기를 시작해 끝까지 간다"
    assert _job(n)["state"] == "done"


# ── 겹친 요청(결정 70) ──────────────────────────────────────────────────────

def test_overlap_running_redirects_waiting_gets_cancelled(pair, monkeypatch):
    sha_b = _two(pair)
    n1, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    assert _job(n1)["state"] == "wait_confirm"
    n2, msg = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    assert n2 == n1 + 1 and msg == ""
    st = remoteview.load(KEY)
    assert st["last_job"]["no"] == n2      # 기다리던 n1 은 「취소됨 — 새 요청이 왔다」로 끝났다
    _c, old = remoteview.render_progress(KEY, n1)
    assert "지난 작업이다" in old
    # 바꾸는 중(run) — 둘째는 새 작업을 만들지 않고 첫째 번호를 받는다
    got = {}
    monkeypatch.setattr(remoteview, "_spawn", lambda fn: got.setdefault("fn", fn))
    n3, msg3 = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    assert _job(n3)["state"] == "run"
    n4, msg4 = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    assert n4 == n3 and msg4 == "원격 보기를 이미 바꾸는 중이었다 — for-b 로. 이 요청(for-a)은 받지 않았다"
    n5, msg5 = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    assert n5 == n3 and msg5 == ""
    assert remoteview.load(KEY)["next_job"] == n3 + 1


def test_waiting_job_cancelled_by_new_request_has_note(pair):
    sha_b = _two(pair)
    n1, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    _push(pair, "for-c", {"c.txt": "1\n"}, "c", start="origin/develop")
    n2, _m = remoteview.start_switch(KEY, "origin/for-c", "", "/o")
    j = _job(n2)
    assert j["replaced"] == {"no": n1, "branch": "origin/for-b", "note": "취소됨 — 새 요청이 왔다"}
    _c, page = remoteview.render_progress(KEY, n2)
    assert "취소됨 — 새 요청이 왔다" in page


# ── 실패·직전(결정 12·19·63·66·84) ──────────────────────────────────────────

def test_last_failure_cleared_only_by_next_success_not_by_cancel_and_prev_kept(pair, monkeypatch):
    sha_b = _two(pair)
    st0 = remoteview.load(KEY)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    real = remoteview.switch_files

    def boom(key, sha):
        raise remoteview.RemoteViewError("fatal: Unable to write new index file: No space left on device")
    monkeypatch.setattr(remoteview, "switch_files", boom)
    remoteview.go(KEY, n, stash=False)
    st = remoteview.load(KEY)
    assert _job(n)["state"] == "failed"
    lf = st["last_failure"]
    assert lf["branch"] == "origin/for-b" and lf["why"] == "disk" and "No space left" in lf["err"]
    assert st["prev"] == st0["prev"] and st["cur"] == st0["cur"], "실패는 prev·cur 를 옮기지 않는다"
    _c, page = remoteview.render_progress(KEY, n)
    assert page.index("원격 보기는 그대로") < page.index("디스크") < page.index("No space left")
    monkeypatch.setattr(remoteview, "switch_files", real)
    monkeypatch.setattr(fetchstate, "age_sec", lambda *a, **k: 5.0)
    n2, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    remoteview.cancel(KEY, n2)
    assert remoteview.load(KEY)["last_failure"] == lf, "취소는 실패 표식을 안 지운다"
    n3, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    remoteview.go(KEY, n3, stash=False)
    st = remoteview.load(KEY)
    assert st["last_failure"] is None and st["cur"]["branch"] == "origin/for-b"
    assert st["prev"]["branch"] == "origin/for-a"


def test_lock_failure_screen_shows_path_age_and_copy_only(pair, monkeypatch):
    sha_b = _two(pair)
    gitdir = git(_rv(), "rev-parse", "--absolute-git-dir")
    lock = os.path.join(gitdir, "index.lock")
    open(lock, "w").close()
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    remoteview.go(KEY, n, stash=False)
    j = _job(n)
    assert j["state"] == "failed" and j["why"] == "lock"
    assert j["lock"]["path"] == lock and j["lock"]["running"] is False
    _c, page = remoteview.render_progress(KEY, n)
    assert "잠금 파일" in page and ui.esc(lock) in page and "명령 복사" in page
    assert f'data-copy="{ui.esc(f"rm {chr(39)}{lock}{chr(39)}")}"' in page
    assert os.path.exists(lock), "지우지 않는다"
    assert remoteview.load(KEY)["last_failure"]["why"] == "lock"


def test_back_to_deleted_branch_uses_kept_sha(pair):
    sha_b = _two(pair)
    sha_a = remoteview.load(KEY)["cur"]["sha"]
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    remoteview.go(KEY, n, stash=False)
    git(pair.mate, "push", "-q", "origin", ":for-a")             # 팀원이 지웠다
    git(pair.mine, "update-ref", "-d", "refs/remotes/origin/for-a")   # 원격 추적 ref 도 없다
    n2, _m = remoteview.start_switch(KEY, "", "", "/o", kind="back")
    j = _job(n2)
    assert j["kind"] == "back" and j["branch"] == "origin/for-a" and j["target"] == sha_a
    remoteview.go(KEY, n2, stash=False)
    st = remoteview.load(KEY)
    assert remoteview.head(KEY) == sha_a and st["cur"]["branch"] == "origin/for-a"
    assert st["prev"]["branch"] == "origin/for-b"


def test_back_without_prev_is_refused(pair):
    _create(pair, "for-a")
    with pytest.raises(remoteview.RemoteViewError):
        remoteview.start_switch(KEY, "", "", "/o", kind="back")


# ── 되살리기(결정 11) ───────────────────────────────────────────────────────

def _kept(pair):
    sha_b = _two(pair)
    with open(os.path.join(_rv(), "a.txt"), "w") as f:
        f.write("a1\n내 줄\na3\n")
    kn = remoteview.keep(KEY, "origin/for-a")
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    remoteview.go(KEY, n, stash=False)
    return kn, sha_b


def test_restore_branch_switches_to_keep_base_moves_prev_and_drops_keep(pair):
    kn, sha_b = _kept(pair)
    base = remoteview.keeps(KEY)[0].base
    n = remoteview.start_restore(KEY, kn, "branch", "/o/remote-view/edge/stash")
    assert _job(n)["state"] == "wait_confirm"
    remoteview.go(KEY, n, stash=False, to="branch")
    st = remoteview.load(KEY)
    assert _job(n)["state"] == "done" and remoteview.head(KEY) == base
    assert open(os.path.join(_rv(), "a.txt")).read() == "a1\n내 줄\na3\n"
    assert remoteview.keeps(KEY) == [] and st["cur"]["branch"] == "origin/for-a"
    assert st["prev"]["branch"] == "origin/for-b"


def test_restore_clash_stops_with_nothing_changed_and_s10(pair):
    kn, sha_b = _kept(pair)
    # 지금 원격 보기(for-b)를 a.txt 가 같은 줄이 다르게 든 커밋으로 — 지금 위에 얹으면 겹친다
    clash = _push(pair, "for-b", {"a.txt": "a1\n남의 줄\na3\n"}, "겹치는 커밋")
    git(pair.mine, "fetch", "-q", "origin")
    git(_rv(), "checkout", "-q", "--detach", clash)
    st = remoteview.load(KEY)
    st["cur"]["sha"] = clash
    remoteview.save(KEY, st)
    before = git(_rv(), "status", "--porcelain")
    n = remoteview.start_restore(KEY, kn, "here", "/o")
    j = _job(n)
    assert j["state"] == "stopped_clash" and j["clash_why"] == "clash"
    assert git(_rv(), "status", "--porcelain") == before and remoteview.head(KEY) == clash
    assert [k.n for k in remoteview.keeps(KEY)] == [kn]
    assert remoteview.load(KEY)["last_failure"] is None
    assert remoteview.next_url(KEY, j) == f"/o/remote-view/{KEY}/stash?clash={kn}"
    code, page = remoteview.render_stash(KEY, clash=str(kn))
    assert code == 200 and "되살리지 못했다 — 겹친다" in page


def test_restore_here_with_dirty_is_stopped_clash_without_last_failure(pair):
    kn, _sha_b = _kept(pair)
    with open(os.path.join(_rv(), "b.txt"), "a") as f:
        f.write("편집\n")
    n = remoteview.start_restore(KEY, kn, "here", "/o")
    j = _job(n)
    assert j["state"] == "stopped_clash" and j["clash_why"] == "dirty"
    assert remoteview.load(KEY)["last_failure"] is None
    _c, page = remoteview.render_stash(KEY, clash=str(kn))
    assert "고친 파일이 있다" in page


def test_restore_branch_with_dirty_keeps_current_edit_first(pair):
    kn, _sha_b = _kept(pair)
    with open(os.path.join(_rv(), "b.txt"), "a") as f:
        f.write("지금 편집\n")
    n = remoteview.start_restore(KEY, kn, "branch", "/o")
    j = _job(n)
    assert j["state"] == "wait_confirm" and j["dirty"] == ["b.txt"]
    _c, page = remoteview.render_progress(KEY, n)
    assert "보관하고 for-a 로 바꾸고 되살리기" in page
    remoteview.go(KEY, n, stash=True, to="branch")
    assert _job(n)["state"] == "done"
    ks = remoteview.keeps(KEY)
    assert len(ks) == 1 and ks[0].files == ["b.txt"] and ks[0].branch == "origin/for-b"


def test_restore_here_keeps_prev_and_last_failure(pair):
    kn, _sha_b = _kept(pair)
    st = remoteview.load(KEY)
    st["last_failure"] = {"branch": "origin/x", "at": "2026-10-30T10:00:00", "err": "e", "why": ""}
    remoteview.save(KEY, st)
    # 지금 위에 얹으려면 a.txt 가 보관 때와 같아야 한다 — 원격 보기 HEAD 를 for-a 끝으로 두고 cur 를 그것으로 적는다.
    tip = git(pair.mine, "rev-parse", "origin/for-a")
    git(_rv(), "checkout", "-q", "--detach", tip)
    st = remoteview.load(KEY)
    st["cur"] = {"branch": "origin/for-b", "sha": tip, "at": st["cur"]["at"]}
    remoteview.save(KEY, st)
    st0 = remoteview.load(KEY)
    n = remoteview.start_restore(KEY, kn, "here", "/o")
    assert _job(n)["state"] == "wait_confirm"
    remoteview.go(KEY, n, stash=False, to="here")
    st = remoteview.load(KEY)
    assert _job(n)["state"] == "done" and remoteview.head(KEY) == tip
    assert st["prev"] == st0["prev"] and st["cur"] == st0["cur"]
    assert st["last_failure"] == st0["last_failure"]
    assert remoteview.keeps(KEY) == []


# ── 재시작(결정 63·70·84) ───────────────────────────────────────────────────

def test_restart_marks_running_unknown_and_waiting_cancelled(pair, monkeypatch):
    sha_b = _two(pair)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    assert _job(n)["state"] == "wait_confirm"
    monkeypatch.setattr(remoteview, "BOOT", "other-boot")
    j = _job(n)
    assert j["state"] == "cancelled" and j["note"] == "콘솔이 다시 켜졌다"
    st = remoteview.load(KEY)
    st["last_job"]["state"] = "run"
    st["last_job"]["boot"] = "older-boot"
    remoteview.save(KEY, st)
    j = _job(n)
    assert j["state"] == "unknown"
    assert j["note"] == f"콘솔이 다시 켜져 결과를 모른다 — 원격 보기는 지금 {remoteview.head(KEY)[:10]}"
    assert remoteview.load(KEY)["last_failure"] is None


def test_restart_clears_half_made_folder_but_never_index_lock(pair, monkeypatch):
    _push(pair, "for-a", {"a.txt": "1\n"}, "a")
    os.makedirs(os.path.join(_rv(), "half"))
    n, _m = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    j = _job(n)
    assert j["steps"][0]["name"] == "만들다 만 원격 보기 치우기" and j["state"] == "done"
    assert not os.path.exists(os.path.join(_rv(), "half"))
    gitdir = git(_rv(), "rev-parse", "--absolute-git-dir")
    lock = os.path.join(gitdir, "index.lock")
    open(lock, "w").close()
    _push(pair, "for-b", {"b.txt": "1\n"}, "b", start="origin/develop")
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])
    n2, _m = remoteview.start_switch(KEY, "origin/for-b", "", "/o")
    assert "만들다 만 원격 보기 치우기" not in [s["name"] for s in _job(n2)["steps"]]
    remoteview.go(KEY, n2, stash=False)
    assert _job(n2)["state"] == "failed" and os.path.exists(lock)


# ── 파일을 바꾸는 git 의 타임아웃(머지 전 리뷰) ─────────────────────────────

def _spy_timeouts(monkeypatch):
    """remoteview 가 띄운 git 마다 (인자 몇 개, timeout)."""
    seen = []
    real = subprocess.run

    def spy(argv, *a, **kw):
        if argv[:1] == ["git"]:
            seen.append((argv, kw.get("timeout")))
        return real(argv, *a, **kw)
    monkeypatch.setattr(remoteview.subprocess, "run", spy)
    return seen


def _sub(argv):
    """`git -c … -C <자리> <하위 명령…>` 의 하위 명령 둘."""
    i = argv.index("-C")
    return tuple(argv[i + 2:i + 4])


def test_file_changing_git_gets_long_timeout_reads_keep_short(pair, monkeypatch):
    seen = _spy_timeouts(monkeypatch)
    sha_b = _two(pair)                                          # 처음 만들기 — worktree add
    with open(os.path.join(_rv(), "a.txt"), "a") as f:
        f.write("고침\n")
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    remoteview.go(KEY, n, stash=True)                           # 보관(add -A·reset·clean) → checkout
    assert _job(n)["state"] == "done"
    long_, short = remoteview.GIT_WRITE_TIMEOUT_SEC, remoteview.GIT_TIMEOUT_SEC
    assert long_ >= 1800 and short == 120
    by = {}
    for argv, t in seen:
        by.setdefault(_sub(argv), set()).add(t)
    for sub in (("worktree", "add"), ("checkout", "--detach"), ("add", "-A"), ("reset", "--hard"),
                ("clean", "-fdq")):
        assert by.get(sub) == {long_}, (sub, by.get(sub))
    for sub in (("rev-parse", "--verify"), ("status", "--porcelain")):
        assert by.get(sub) == {short}, (sub, by.get(sub))


def _timeout_on(monkeypatch, word):
    real = subprocess.run

    def run(argv, *a, **kw):
        if argv[:1] == ["git"] and word in argv:
            raise subprocess.TimeoutExpired(argv, kw.get("timeout"))
        return real(argv, *a, **kw)
    monkeypatch.setattr(remoteview.subprocess, "run", run)


def test_switch_timeout_ends_unknown_with_head_not_failed(pair, monkeypatch):
    sha_b = _two(pair)
    st0 = remoteview.load(KEY)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    _timeout_on(monkeypatch, "checkout")
    remoteview.go(KEY, n, stash=False)
    j = _job(n)
    assert j["state"] == "unknown" and j["state"] != "failed"
    assert "결과를 모른다" in j["note"] and remoteview.head(KEY)[:10] in j["note"]
    assert f"{remoteview.GIT_WRITE_TIMEOUT_SEC}초" in j["note"]
    assert all(s["state"] not in ("run", "hold") for s in j["steps"])
    st = remoteview.load(KEY)
    assert st["last_failure"] == st0["last_failure"] and st["cur"] == st0["cur"]
    _c, page = remoteview.render_progress(KEY, n)
    assert "결과를 모른다" in page and "바꾸지 못했다" not in page


def test_read_timeout_still_fails(pair, monkeypatch):
    sha_b = _two(pair)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    _timeout_on(monkeypatch, "status")                          # 다시 세기 — 읽기다
    remoteview.go(KEY, n, stash=False)
    assert _job(n)["state"] == "failed"


def _lock_initializing(path):
    gitdir = git(path, "rev-parse", "--absolute-git-dir")
    with open(os.path.join(gitdir, "locked"), "w") as f:
        f.write("initializing")


def test_locked_initializing_entry_is_half_made_and_recreated(pair, monkeypatch):
    """`worktree add` 가 죽으면 `locked initializing` 항목이 남는다 — 다음 바꾸기가 있는 원격 보기로 보지 않는다."""
    sha_a = _push(pair, "for-a", {"a.txt": "1\n"}, "a")
    git(pair.mine, "worktree", "add", "-q", "--detach", _rv(), sha_a)
    _lock_initializing(_rv())
    os.unlink(os.path.join(_rv(), "a.txt"))                    # 반쯤 체크아웃된 자리
    assert "locked initializing" in git(pair.mine, "worktree", "list", "--porcelain")
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])
    n, _m = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    j = _job(n)
    assert j["steps"][0]["name"] == "만들다 만 원격 보기 치우기"
    assert j["state"] == "done" and remoteview.head(KEY) == sha_a
    assert os.path.exists(os.path.join(_rv(), "a.txt"))
    assert not re.search(r"(?m)^locked", git(pair.mine, "worktree", "list", "--porcelain"))


def test_locked_initializing_with_running_git_is_left_alone(pair, monkeypatch):
    sha_a = _push(pair, "for-a", {"a.txt": "1\n"}, "a")
    git(pair.mine, "worktree", "add", "-q", "--detach", _rv(), sha_a)
    _lock_initializing(_rv())
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [f"4242 git checkout --detach {_rv()}"])
    n, _m = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    j = _job(n)
    assert j["state"] == "failed" and "git 이 아직 돈다" in j["err"]
    assert os.path.isdir(_rv()) and "locked initializing" in git(pair.mine, "worktree", "list", "--porcelain")


def test_other_lock_reason_and_normal_view_are_not_half_made(pair, monkeypatch):
    sha_b = _two(pair)
    git(pair.mine, "worktree", "lock", "--reason", "사람이 잠금", _rv())
    monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    assert "만들다 만 원격 보기 치우기" not in [s["name"] for s in _job(n)["steps"]]
    assert _job(n)["state"] == "wait_confirm"
    remoteview.go(KEY, n, stash=False)
    assert _job(n)["state"] == "done" and remoteview.head(KEY) == sha_b


def test_cancel_first_create_removes_locked_half_with_double_force(pair, monkeypatch):
    _push(pair, "for-a", {"a.txt": "1\n"}, "a")
    real = remoteview.ensure

    def ensure_lock_then_cancel(key, sha):
        real(key, sha)
        _lock_initializing(_rv())
        remoteview.cancel(key, _job()["no"])
    monkeypatch.setattr(remoteview, "ensure", ensure_lock_then_cancel)
    n, _m = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    assert _job(n)["state"] == "cancelled"
    assert not remoteview.listed(KEY) and not os.path.exists(_rv())


# ── 끝 화면·주소(결정 13·15·68) ─────────────────────────────────────────────

def test_done_next_is_slug_or_code_url(pair, monkeypatch):
    monkeypatch.setattr(config, "CODE_SERVER_BASE", "https://cs.example:8443")
    sha_b = _two(pair)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    remoteview.go(KEY, n, stash=False)
    assert remoteview.next_url(KEY, _job(n)) == f"/o/remote-view-{KEY}"
    n2, _m = remoteview.start_switch(KEY, "origin/for-a", "", "/code/x", path="a.txt")
    remoteview.go(KEY, n2, stash=False)
    u = remoteview.next_url(KEY, _job(n2))
    assert u.startswith("https://cs.example:8443/?")
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(u).query)
    assert q["folder"] == [_rv()]
    assert json.loads(q["payload"][0])[1][1].endswith(_rv() + "/a.txt")
    code, obj = remoteview.job_json(KEY, n2)
    assert code == 200 and obj["state"] == "done" and obj["next"] == u
    assert set(obj) >= {"state", "steps", "html", "next"} and all(set(s) == {"name", "state", "sec"}
                                                                   for s in obj["steps"])


def test_done_screen_says_commits_came_after_seen(pair):
    _create(pair, "for-a")
    seen = git(pair.mine, "rev-parse", "origin/for-a")
    _push(pair, "for-a", {"a2.txt": "1\n"}, "더 옴 1")
    _push(pair, "for-a", {"a3.txt": "1\n"}, "더 옴 2")
    n, _m = remoteview.start_switch(KEY, "origin/for-a", seen, "/o")
    remoteview.go(KEY, n, stash=False)
    _c, page = remoteview.render_progress(KEY, n)
    assert "누를 때 본 커밋 뒤로 커밋 2개가 더 왔다 — 그것까지 연다" in page


def test_old_and_unknown_job_numbers(pair):
    n = _create(pair, "for-a")
    assert remoteview.job_json(KEY, n + 5)[0] == 404
    _create_b = _push(pair, "for-b", {"b.txt": "1\n"}, "b", start="origin/develop")
    n2, _m = remoteview.start_switch(KEY, "origin/for-b", _create_b, "/o")
    code, obj = remoteview.job_json(KEY, n)
    assert code == 200 and obj["state"] == "old" and "지난 작업이다 — 원격 보기는 지금 for-a" in obj["html"]
    assert n2 == n + 1


def test_switch_branch_name_with_parens_reaches_job(pair):
    _create(pair, "for-a")
    name = "feature/x(y)"
    sha = _push(pair, name, {"p.txt": "1\n"}, "괄호", start="origin/develop")
    n, _m = remoteview.start_switch(KEY, f"origin/{name}", sha, "/o")
    j = _job(n)
    assert j["branch"] == f"origin/{name}" and j["state"] == "wait_confirm" and j["target"] == sha
    form = remoteview.switch_form(KEY, f"origin/{name}", sha, "/o", label="원격 보기 바꿔 열기")
    assert f'value="{ui.esc("origin/" + name)}"' in form
    assert 'action="/o/remote-view/edge/switch"' in form and 'name="token"' in form


def test_unknown_branch_is_lookup_error(pair):
    _create(pair, "for-a")
    with pytest.raises(LookupError):
        remoteview.start_switch(KEY, "origin/nope", "", "/o")
    with pytest.raises(LookupError):
        remoteview.start_switch(KEY, "origin/-x", "", "/o")


def test_switch_form_new_tab_and_classes(pair):
    f = remoteview.switch_form(KEY, "origin/for-a", "ab" * 20, "/code/x", label="원격 보기 바꿔 이 파일 열기",
                               path="a.txt", new_tab=True)
    assert 'target="_blank"' in f and 'name="path" value="a.txt"' in f and 'class="btn sm quiet"' in f
    f2 = remoteview.switch_form(KEY, "origin/for-a", "", "/o", label="x", primary=True)
    assert 'class="btn sm"' in f2 and "target=" not in f2


def test_view_state_summary(pair, monkeypatch):
    assert remoteview.view_state(KEY)["exists"] is False
    sha_b = _two(pair)
    n, _m = remoteview.start_switch(KEY, "origin/for-b", sha_b, "/o")
    vs = remoteview.view_state(KEY)
    assert vs["exists"] and vs["head_known"] and vs["cur"]["branch"] == "origin/for-a"
    assert vs["job"] == {"no": n, "state": "wait_confirm", "branch": "origin/for-b"}
    assert vs["keeps"] == 0 and vs["failure"] is None


# ── 콘솔 주소(결정 13·92, C30) ──────────────────────────────────────────────

@pytest.fixture
def live(pair, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        yield c


def test_post_switch_303_and_progress_get_does_not_create_job(pair, live):
    sha_b = _two(pair)
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/switch",
                              {"branch": "origin/for-b", "seen": sha_b, "back": "/o"}, token=TOKEN)
    st = remoteview.load(KEY)
    n = st["last_job"]["no"]
    assert code == 303 and loc == f"/o/remote-view/{KEY}?job={n}&go=1"
    nxt = st["next_job"]
    for _ in range(2):
        code, page = live.get(f"/o/remote-view/{KEY}?job={n}")
        assert code == 200 and "바꾸기 전 확인" in page and "data-rvjob=" in page
    assert remoteview.load(KEY)["next_job"] == nxt
    code, body = live.get(f"/o/remote-view/{KEY}/job/{n}")
    obj = json.loads(body)
    assert code == 200 and obj["state"] == "wait_confirm"
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/job/{n}/go", {"stash": "0"}, token=TOKEN)
    assert code == 303 and loc == f"/o/remote-view/{KEY}?job={n}&go=1"
    assert remoteview.head(KEY) == sha_b
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/switch", {"branch": "origin/for-a", "back": "/o"}, token=TOKEN)
    n2 = remoteview.load(KEY)["last_job"]["no"]
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/job/{n2}/as-is", {}, token=TOKEN)
    assert code == 303 and loc == f"/o/remote-view-{KEY}" and _job(n2)["state"] == "opened_as_is"
    code, loc, _b = live.get_raw(f"/o/remote-view/{KEY}/stash")
    assert code == 200


def test_post_switch_overlap_carries_busy_line(pair, live, monkeypatch):
    sha_b = _two(pair)
    monkeypatch.setattr(remoteview, "_spawn", lambda fn: None)       # 첫째가 도는 중에 멈춰 있다
    live.post(f"/o/remote-view/{KEY}/switch", {"branch": "origin/for-b", "back": "/o"}, token=TOKEN)
    n = remoteview.load(KEY)["last_job"]["no"]
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/switch", {"branch": "origin/for-a", "back": "/o"}, token=TOKEN)
    assert code == 303 and loc.startswith(f"/o/remote-view/{KEY}?job={n}&")
    code, page = live.get(loc)
    assert "원격 보기를 이미 바꾸는 중이었다 — for-b 로. 이 요청(for-a)은 받지 않았다" in page


def test_post_cancel_and_stash_restore_drop(pair, live):
    kn, sha_b = _kept(pair)
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/switch", {"branch": "origin/for-a", "back": "/o"}, token=TOKEN)
    n = remoteview.load(KEY)["last_job"]["no"]
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/cancel", {"job": str(n)}, token=TOKEN)
    assert code == 303 and loc == "/o"
    code, page = live.get(f"/o/remote-view/{KEY}/stash")
    assert code == 200 and "for-a 로 바꾸고 되살리기" in page and "이 묶음 지우기" in page
    assert "return confirm(" in page and f"/git/{KEY}/" in page
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/stash/{kn}/restore", {"to": "branch", "back": "/o"}, token=TOKEN)
    n2 = remoteview.load(KEY)["last_job"]["no"]
    assert code == 303 and loc == f"/o/remote-view/{KEY}?job={n2}&go=1" and _job(n2)["kind"] == "restore"
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/cancel", {"job": str(n2)}, token=TOKEN)
    assert code == 303
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/stash/{kn}/drop", {}, token=TOKEN)
    assert code == 303 and loc == f"/o/remote-view/{KEY}/stash" and remoteview.keeps(KEY) == []
    code, loc, _b = live.post(f"/o/remote-view/{KEY}/stash/{kn}/drop", {}, token=TOKEN)
    assert code == 404


def test_back_must_be_same_origin_path(pair, live):
    _create(pair, "for-a")
    sha = _push(pair, "for-b", {"b.txt": "1\n"}, "b", start="origin/develop")
    for bad in ("https://x", "//evil/x", "/a\\b", "o"):
        live.post(f"/o/remote-view/{KEY}/switch", {"branch": "origin/for-b", "seen": sha, "back": bad}, token=TOKEN)
        j = remoteview.load(KEY)["last_job"]
        assert j["back"] == "/o", bad
        remoteview.cancel(KEY, j["no"])


def test_bad_token_403_unknown_key_404(pair, live):
    _create(pair, "for-a")
    code, _loc, _b = live.post(f"/o/remote-view/{KEY}/switch", {"branch": "origin/for-a"}, token="nope")
    assert code == 403
    code, _loc, _b = live.post("/o/remote-view/nope/switch", {"branch": "origin/for-a"}, token=TOKEN)
    assert code == 404
    code, _loc, _b = live.post(f"/o/remote-view/{KEY}/switch", {"branch": "origin/zzz"}, token=TOKEN)
    assert code == 404
    code, _loc, _b = live.post(f"/o/remote-view/{KEY}/job/99/go", {}, token=TOKEN)
    assert code == 404
    code, _b = live.get(f"/o/remote-view/{KEY}?job=99")
    assert code == 404
    code, _b = live.get("/o/remote-view/nope?job=1")
    assert code == 404


def test_team_mode_new_paths_are_404(pair, monkeypatch, tmp_path):
    import auth
    import people
    import sesstoken
    import tracker
    _create(pair, "for-a")
    nxt = remoteview.load(KEY)["next_job"]
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    monkeypatch.setattr(config, "BASE_PATH", "")
    monkeypatch.setattr(config, "GITHUB_LOGIN", {"client_id": "", "secret_file": "/nonexistent"})
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(sesstoken, "SERVICE_TOKEN_PATH", str(tmp_path / "service-token"))
    c = tracker.connect()
    try:
        uid = people.add(c, "mia", role="admin")
        cookie, csrf = auth.login_start(c, uid, ip="127.0.0.1", ua="t")
    finally:
        c.close()
    hdr = {"Cookie": f"{auth.COOKIE}={cookie}"}
    try:
        with LiveConsole() as lc:
            for path in (f"/o/remote-view/{KEY}?job=1", f"/o/remote-view/{KEY}/job/1", f"/o/remote-view/{KEY}/stash"):
                code, _h, _b = lc.request("GET", path, dict(hdr))
                assert code == 404, path
            body = urllib.parse.urlencode({"token": csrf, "branch": "origin/for-a", "back": "/o"}).encode()
            code, _h, _b = lc.request("POST", f"/o/remote-view/{KEY}/switch", {
                **hdr, "Content-Type": "application/x-www-form-urlencoded"}, body)
            assert code == 404
    finally:
        auth.clear()
    assert remoteview.load(KEY)["next_job"] == nxt


# ── rvjob.js(결정 13·68, node) ──────────────────────────────────────────────

_JS_HARNESS = r"""
var W = {timers: [], calls: [], replaced: [], clip: [], hist: []};
function box(state, go){
  return {attrs: {'data-rvjob': '/o/remote-view/edge/job/3', 'data-poll-ms': '1000', 'data-hold-ms': '1000',
    'data-state': state, 'data-next': '/o/remote-view-edge', 'data-go': go, 'data-err-max': '5'},
    innerHTML: '', getAttribute: function(k){ return k in this.attrs ? this.attrs[k] : null; },
    setAttribute: function(k, v){ this.attrs[k] = String(v); }};
}
function run(src, b, replies){
  var listeners = {};
  global.window = {WD_BASE: ''};
  global.document = {querySelector: function(s){ return s === '[data-rvjob]' ? b : null; },
    addEventListener: function(t, f){ listeners[t] = f; }};
  global.location = {href: 'https://h/o/remote-view/edge?job=3&go=1', pathname: '/o/remote-view/edge',
    search: '?job=3&go=1', hash: '', replace: function(u){ W.replaced.push(u); }};
  global.history = {state: null, replaceState: function(s, t, u){ W.hist.push(u); }};
  global.URL = require('url').URL;
  Object.defineProperty(global, 'navigator', {configurable: true, writable: true,
    value: {clipboard: {writeText: function(t){ W.clip.push(t); return Promise.resolve(); }}}});
  global.setTimeout = function(fn, ms){ W.timers.push({fn: fn, ms: ms}); };
  global.fetch = function(u){ W.calls.push(u); var o = replies.shift();
    if (o === 'ERR') return Promise.reject(new Error('net'));             // 끊김
    if (o === 500) return Promise.resolve({ok: false, json: function(){ return Promise.resolve(null); }});
    return Promise.resolve({ok: true, json: function(){ return Promise.resolve(o); }}); };
  eval(src);
  return listeners;
}
async function tick(){ var t = W.timers.shift(); if (t) { t.fn(); } for (var i = 0; i < 5; i++) await Promise.resolve(); return t; }
"""


def _node(js):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — rvjob.js 동작 검사를 건너뛴다")
    p = subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def test_rvjob_js_polls_only_while_run_and_replaces_after_hold():
    src = json.dumps(ui.RVJOB_JS)
    out = _node(_JS_HARNESS + "(async function(){\n"
                f"var b = box('run', '1'); run({src}, b, [{{state: 'run', html: 'A'}},"
                " {state: 'done', html: 'B', next: '/o/remote-view-edge'}]);\n"
                "var first = W.timers[0].ms; await tick(); var afterRun = W.calls.length + ':' + W.timers.length;"
                " await tick(); var holdMs = W.timers.length ? W.timers[0].ms : -1; var before = W.replaced.length;"
                " await tick();\n"
                "console.log(JSON.stringify({first: first, afterRun: afterRun, html: b.innerHTML, holdMs: holdMs,"
                " before: before, replaced: W.replaced, calls: W.calls.length, hist: W.hist}));})();")
    assert out["first"] == 1000 and out["afterRun"] == "1:1"
    assert out["html"] == "B" and out["holdMs"] == 1000 and out["before"] == 0
    assert out["replaced"] == ["/o/remote-view-edge"] and out["calls"] == 2
    assert out["hist"] == ["/o/remote-view/edge?job=3"], "go=1 을 걷어 다시 열면 넘어가지 않는다"


def test_rvjob_js_waiting_stops_and_reopened_done_does_not_jump():
    src = json.dumps(ui.RVJOB_JS)
    out = _node(_JS_HARNESS + "(async function(){\n"
                f"var b = box('run', '0'); run({src}, b, [{{state: 'wait_confirm', html: 'W'}}]);\n"
                "await tick(); var waiting = W.timers.length;\n"
                f"W.timers = []; W.calls = []; var d = box('done', '0'); run({src}, d, []);\n"
                "var doneTimers = W.timers.length;\n"
                f"W.timers = []; var g = box('done', '1'); run({src}, g, []); var goTimers = W.timers.length;"
                " await tick();\n"
                "console.log(JSON.stringify({waiting: waiting, html: b.innerHTML, doneTimers: doneTimers,"
                " goTimers: goTimers, replaced: W.replaced}));})();")
    assert out["waiting"] == 0 and out["html"] == "W"
    assert out["doneTimers"] == 0, "끝난 작업 주소를 다시 열면 넘어가지 않는다"
    assert out["goTimers"] == 1 and out["replaced"] == ["/o/remote-view-edge"]


def test_rvjob_js_copy_only_writes_clipboard():
    src = json.dumps(ui.RVJOB_JS)
    out = _node(_JS_HARNESS + "(function(){\n"
                f"var ls = run({src}, null, []);\n"
                "var btn = {getAttribute: function(){ return \"rm '/x/index.lock'\"; }};\n"
                "var ev = {target: {closest: function(s){ return s === '[data-copy]' ? btn : null; }},"
                " preventDefault: function(){ ev.pd = 1; }};\n"
                "ls.click(ev);\n"
                "console.log(JSON.stringify({clip: W.clip, pd: ev.pd || 0, calls: W.calls.length}));})();")
    assert out == {"clip": ["rm '/x/index.lock'"], "pd": 1, "calls": 0}


def test_rvjob_js_retries_errors_with_backoff_then_stops():
    """머지 전 리뷰 — 한 번 못 읽었다고 영영 멈추지 않는다. 오류마다 간격을 두 배로 `data-err-max` 번까지 다시
    읽고, 읽히면 간격·횟수가 처음으로 돌아가며, 상한을 넘기면 멈추고 조각을 바꾸지 않는다."""
    src = json.dumps(ui.RVJOB_JS)
    out = _node(_JS_HARNESS + "(async function(){\n"
                f"var b = box('run', '0'); b.innerHTML = 'X'; run({src}, b, ['ERR', 500, {{state: 'run', html: 'R'}},"
                " 'ERR', 'ERR', 'ERR', 'ERR', 'ERR', 'ERR']);\n"
                "var ms = []; for (var i = 0; i < 12 && W.timers.length; i++) { ms.push(W.timers[0].ms); await tick(); }\n"
                "console.log(JSON.stringify({ms: ms, calls: W.calls.length, html: b.innerHTML,"
                " state: b.attrs['data-state']}));})();")
    assert out["ms"] == [1000, 2000, 4000, 1000, 2000, 4000, 8000, 16000, 32000]
    assert out["calls"] == 9 and out["html"] == "R" and out["state"] == "run"


def test_progress_and_fetch_state_carry_error_retry_cap(pair):
    import remotebranch
    n = _create(pair, "for-a")
    _c, page = remoteview.render_progress(KEY, n)
    assert f'data-err-max="{remotebranch.POLL_ERR_MAX}"' in page and remotebranch.POLL_ERR_MAX == 5


_FP_HARNESS = r"""
var W = {timers: [], calls: []};
var el = {attrs: {'data-fetchpoll': '/code/fetch-state?repo=edge&screen=o', 'data-poll-ms': '1000',
  'data-since': '3', 'data-err-max': '5'},
  getAttribute: function(k){ return k in this.attrs ? this.attrs[k] : null; },
  setAttribute: function(k, v){ this.attrs[k] = String(v); }, querySelectorAll: function(){ return []; }};
global.window = {WD_BASE: ''};
global.document = {querySelectorAll: function(s){ return s === '[data-fetchpoll]' ? [el] : []; },
  dispatchEvent: function(){}};
global.location = {href: 'https://h/o', pathname: '/o', search: '', hash: ''};
global.history = {state: null, replaceState: function(){}};
global.URL = require('url').URL;
global.setTimeout = function(fn, ms){ W.timers.push({fn: fn, ms: ms}); };
global.setInterval = function(){};
var replies = [];
global.fetch = function(u){ W.calls.push(u); var o = replies.shift();
  if (o === 'ERR') return Promise.reject(new Error('net'));
  if (o === 500) return Promise.resolve({ok: false, json: function(){ return Promise.resolve(null); }});
  return Promise.resolve({ok: true, json: function(){ return Promise.resolve(o); }}); };
async function tick(){ var t = W.timers.shift(); if (t) { t.fn(); } for (var i = 0; i < 5; i++) await Promise.resolve(); return t; }
"""


def test_fetchpoll_js_retries_errors_with_backoff_then_stops():
    src = json.dumps(ui.FETCHPOLL_JS)
    out = _node(_FP_HARNESS + "(async function(){\n"
                "replies = ['ERR', 500, {state: 'run'}, 'ERR', {state: 'done', fetch_no: 4}];\n"
                f"eval({src});\n"
                "var ms = []; for (var i = 0; i < 12 && W.timers.length; i++) { ms.push(W.timers[0].ms); await tick(); }\n"
                "var ok = {ms: ms, calls: W.calls.length, since: el.attrs['data-since']};\n"
                "W.timers = []; W.calls = []; el.attrs['data-since'] = '4';\n"
                "replies = ['ERR', 'ERR', 'ERR', 'ERR', 'ERR', 'ERR', 'ERR'];\n"
                f"eval({src});\n"
                "var ms2 = []; for (var j = 0; j < 12 && W.timers.length; j++) { ms2.push(W.timers[0].ms); await tick(); }\n"
                "console.log(JSON.stringify({ok: ok, ms2: ms2, calls2: W.calls.length,"
                " since2: el.attrs['data-since']}));})();")
    assert out["ok"] == {"ms": [1000, 2000, 4000, 1000, 2000], "calls": 5, "since": "4"}
    assert out["ms2"] == [1000, 2000, 4000, 8000, 16000, 32000] and out["calls2"] == 6
    assert out["since2"] == "4", "상한을 넘기면 멈추고 조각을 안 바꾼다"


def test_rvjob_js_has_no_literal_app_paths():
    assert not re.search(r"""fetch\(\s*['"`]/""", ui.RVJOB_JS)


# ── 머지 전 재리뷰(취소 직후 새 요청·HEAD 도 못 읽는 unknown) ───────────────

def test_new_request_after_cancel_during_first_create_waits_then_builds(pair, monkeypatch):
    """처음 만들기(A)가 `worktree add` 중일 때 취소하고 바로 B 를 누른다 — B 는 A 의 git 이 도는 반쯤 항목을 보고
    실패하지 않고, A 가 치울 때까지 작업 잠금에서 기다렸다가 B 를 만든다. B 는 진짜 다른 스레드로 돌린다."""
    import threading
    _push(pair, "for-a", {"a.txt": "1\n"}, "a")
    sha_b = _push(pair, "for-b", {"b.txt": "1\n"}, "b", start="origin/develop")
    real = remoteview.ensure
    box = {}

    def run_b():
        try:
            box["nb"] = remoteview.start_switch(KEY, "origin/for-b", "", "/o")[0]
        except Exception as e:                                       # noqa: BLE001
            box["err"] = e

    def ensure_slow(key, sha):
        if box:
            return real(key, sha)
        real(key, sha)
        _lock_initializing(_rv())
        monkeypatch.setattr(remoteview, "_ps_lines", lambda: [
            f"4242 git -c core.hooksPath=/dev/null -C {pair.mine} worktree add --detach {_rv()} {sha}"])
        remoteview.cancel(key, _job()["no"])
        t = threading.Thread(target=run_b, daemon=True)
        box["t"] = t
        t.start()
        t.join(timeout=2)                                            # B 가 잠금에서 기다리는 동안 A 의 git 이 돈다
        monkeypatch.setattr(remoteview, "_ps_lines", lambda: [])    # A 의 `worktree add` 가 끝났다
    monkeypatch.setattr(remoteview, "ensure", ensure_slow)
    remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    box["t"].join(timeout=60)
    assert not box["t"].is_alive(), "B 가 끝나지 않았다"
    assert "err" not in box, box.get("err")
    j = _job(box["nb"])
    assert j["state"] == "done", (j["state"], j.get("err"))
    st = remoteview.load(KEY)
    assert remoteview.head(KEY) == sha_b and st["last_failure"] is None and st["cur"]["branch"] == "origin/for-b"


def test_unknown_when_head_also_times_out_ends_unknown(pair, monkeypatch):
    """파일을 바꾸는 git 이 타임아웃이고 HEAD 를 읽는 git 마저 막히면 — 작업은 `run` 에 남지 않고 `unknown`, 원격
    보기는 「모름」 이다(밖으로 던지지 않는다)."""
    _push(pair, "for-a", {"a.txt": "1\n"}, "a")
    real_run = remoteview._run
    hung = {}

    def run(cwd, *args, **kw):
        if kw.get("write"):
            hung["y"] = 1
            raise remoteview.WriteTimeout("git worktree add 가 1800초 안에 안 끝났다")
        if hung and args[:1] == ("rev-parse",):
            raise remoteview.RemoteViewError("git rev-parse 가 120초 안에 안 끝났다")
        return real_run(cwd, *args, **kw)
    monkeypatch.setattr(remoteview, "_run", run)
    real_isdir = os.path.isdir
    monkeypatch.setattr(remoteview.os.path, "isdir", lambda p: True if hung and p == _rv() else real_isdir(p))
    n, _m = remoteview.start_switch(KEY, "origin/for-a", "", "/o")
    j = _job(n)
    assert j["state"] == "unknown" and "결과를 모른다" in j["note"] and "지금 모름" in j["note"]
    assert remoteview.load(KEY)["last_failure"] is None
