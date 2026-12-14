"""받기 번호·상태·결과(이슈 #1374 Task 2 — spec 5.3, 결정 16·17·64·65·88·94, C28).

지키는 것. ① 받기는 머지 큐와 같은 `git fetch -q origin` 한 명령이고 `--prune` 이 없다. ② 번호는 머지 큐
받기와 한 수열이다 — `push_pending` 을 지나는 길(직접·캐시·뒤 수집)이 모두 센다. ③ 받기 실패는 값으로
남고 터지지 않는다(origin 없는 저장소에서도 화면이 선다). ④ 결과 문장은 그 저장소의 마지막 받기 번호일
때만, 열 때 받기는 팀원 브랜치가 움직였을 때만 선다. 「새로」를 쓰지 않는다. ⑤ `ls-remote` 실패는 「지워짐」
판정을 하지 않는다. ⑥ 팀 모드에서 받기를 띄우지 않고 두 새 주소는 404 다.
"""
import datetime
import json
import os
import subprocess
import sys
import time
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import auth  # noqa: E402
import cache  # noqa: E402
import config  # noqa: E402
import console  # noqa: E402
import fetchstate  # noqa: E402
import helpers  # noqa: E402
import merge_queue  # noqa: E402
import people  # noqa: E402
import remotebranch  # noqa: E402
import tracker  # noqa: E402
from helpers import LiveConsole  # noqa: E402

pytestmark = pytest.mark.usefixtures("code_server_base")

TOKEN = "fetchstate-token"


def _real_git(path, *args, timeout=60):
    """`merge_queue._git` 과 같은 꼴 — conftest 가 그것을 막아 두어 시험이 진짜 git 을 따로 쥔다."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
    p = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, timeout=timeout, env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def _fake_git(calls=None):
    def _git(path, *args, **kw):
        if calls is not None:
            calls.append(args)
        if args[0] == "fetch":
            return 0, ""
        return 0, "0\n"
    return _git


def _wait(cond, timeout=10):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def pair(tmp_path, monkeypatch):
    p = helpers.remote_pair(tmp_path)
    helpers.use_repo(monkeypatch, "edge", str(p.mine))
    return p


def _mine_push(pair, branch, msg):
    """`나` 가 다른 장비에서 올린 브랜치 — mate 복제본에서 작성자만 `나` 로 커밋해 push 한다."""
    helpers.git(pair.mate, "fetch", "-q", "origin")
    helpers.git(pair.mate, "checkout", "-q", "-b", branch, "origin/develop")
    (pair.mate / f"{branch}.txt").write_text("x\n")
    helpers.git(pair.mate, "add", "--", f"{branch}.txt", author="나")
    helpers.git(pair.mate, "commit", "-q", "-m", msg, author="나")
    helpers.git(pair.mate, "push", "-q", "origin", f"{branch}:{branch}", author="나")


# ── 한 수열 · 명령 ──────────────────────────────────────────────────────────

def test_ttl_matches_merge_queue():
    assert fetchstate.TTL_SEC == merge_queue.PUSH_PENDING_TTL


def test_fetch_counts_one_sequence_across_cached_peek_and_handle_push_paths(monkeypatch):
    monkeypatch.setattr(merge_queue, "_git", _fake_git())
    assert fetchstate.state("edge")["fetch_no"] == 0 and fetchstate.state("edge")["state"] == "none"
    merge_queue.push_pending("edge")                                 # handle_push 가 부르는 길(캐시 없음)
    assert fetchstate.state("edge")["fetch_no"] == 1
    merge_queue.push_pending_cached("edge")                          # /merge 화면 — 캐시가 비어 동기로 받는다
    assert fetchstate.state("edge")["fetch_no"] == 2
    cache.invalidate("merge-push-pending-edge")
    assert merge_queue.push_pending_peek("edge") == (None, "")      # 머지 큐 조각(`queue_facts`) — 뒤에서 받는다
    assert _wait(lambda: fetchstate.state("edge")["fetch_no"] == 3)
    assert fetchstate.fetch_now(["edge"]) == {"edge": 4}            # 「지금 받기」 — 같은 캐시 키, 같은 수열
    assert fetchstate.state("claude")["fetch_no"] == 0              # 저장소마다 따로 센다
    assert fetchstate.state("edge")["state"] == "ok"


def test_fetch_command_is_unchanged_and_has_no_prune(monkeypatch):
    calls = []
    monkeypatch.setattr(merge_queue, "_git", _fake_git(calls))
    merge_queue.push_pending("edge")
    assert calls[0] == ("fetch", "-q", "origin")
    assert not any("--prune" in a or "-p" == a for c in calls for a in c)


def test_fetch_result_lists_changed_and_new_remote_names(pair):
    helpers.mate_push(pair, "feat-a", {"a.txt": "1"}, "a1")
    before = remotebranch.all_refs(config.merge_repo("edge"))       # 메모를 채워 둔다
    assert "origin/feat-a" not in [r.name for r in before]
    rc, _out = fetchstate.fetch("edge", str(pair.mine), _real_git)
    assert rc == 0
    r = fetchstate.result("edge")
    assert (r.no, r.new, r.changed, r.how) == (1, ["origin/feat-a"], [], "open")
    # 받기 뒤 ref 메모를 비웠다 — 다음 목록에 새 원격이 선다
    assert "origin/feat-a" in [x.name for x in remotebranch.all_refs(config.merge_repo("edge"))]
    helpers.mate_push(pair, "feat-a", {"a.txt": "2"}, "a2")
    helpers.mate_push(pair, "feat-b", {"b.txt": "1"}, "b1")
    fetchstate.fetch("edge", str(pair.mine), _real_git)
    r = fetchstate.result("edge")
    assert (r.no, r.changed, r.new) == (2, ["origin/feat-a"], ["origin/feat-b"])
    fetchstate.fetch("edge", str(pair.mine), _real_git)              # 아무것도 안 움직인 받기
    assert fetchstate.result("edge")[1:3] == ([], [])


def test_fetch_without_origin_records_failure_not_raise(tmp_path, monkeypatch):
    """Review Focus 2 — origin 리모트가 없는 저장소. 받기는 값으로 실패하고 화면 글은 선다."""
    repo = tmp_path / "solo"
    helpers.git(tmp_path, "init", "-q", "-b", "develop", str(repo))
    helpers.use_repo(monkeypatch, "edge", str(repo))
    monkeypatch.setattr(merge_queue, "_git", _real_git)
    n, err = merge_queue.push_pending("edge")
    assert n is None and "fetch 실패" in err
    st = fetchstate.state("edge")
    assert st["state"] == "fail" and st["fetch_no"] == 1 and st["err"] and "\n" not in st["err"]
    assert st["tried_at"] and st["ok_at"] == ""
    html = fetchstate.status_html("edge")
    assert "origin 에 못 닿았다" in html and "시도)" in html


def test_runner_exception_is_recorded_then_raised(monkeypatch):
    def boom(path, *a, **k):
        raise OSError("끊김")
    with pytest.raises(OSError):
        fetchstate.fetch("edge", "/nonexistent/fake-edge", boom)
    st = fetchstate.state("edge")
    assert st["state"] == "fail" and "끊김" in st["err"] and st["fetch_no"] == 1
    monkeypatch.setattr(merge_queue, "_git", boom)
    n, err = merge_queue.push_pending("edge")                        # push_pending 은 그대로 fail-open
    assert n is None and "끊김" in err and fetchstate.state("edge")["fetch_no"] == 2


def test_lock_conflict_retries_once(monkeypatch):
    calls = []

    def flaky(path, *args, **kw):
        calls.append(args)
        if len(calls) == 1:
            return 1, "error: cannot lock ref 'refs/remotes/origin/x': is at 1 but expected 2"
        return 0, ""
    assert fetchstate.fetch("edge", "/nonexistent/fake-edge", flaky)[0] == 0
    assert len(calls) == 2 and fetchstate.state("edge")["state"] == "ok"
    calls.clear()
    assert fetchstate.fetch("edge", "/nonexistent/fake-edge",
                            lambda p, *a, **k: calls.append(a) or (128, "fatal: unable to access"))[0] == 128
    assert len(calls) == 1                                           # 잠금이 아닌 실패는 다시 치지 않는다
    assert fetchstate.state("edge")["fetch_no"] == 2


def test_last_ok_at_falls_back_to_fetch_head_mtime(pair, tmp_path):
    helpers.git(pair.mine, "fetch", "-q", "origin")                 # 콘솔 밖 받기 — FETCH_HEAD 만 남는다
    fh = pair.mine / ".git" / "FETCH_HEAD"
    os.utime(fh, (1_700_000_000, 1_700_000_000))
    want = datetime.datetime.fromtimestamp(1_700_000_000).isoformat(timespec="seconds")
    assert fetchstate.last_ok_at("edge", str(pair.mine)) == want
    assert fetchstate.age_sec("edge", str(pair.mine)) > 3600
    fetchstate.fetch("edge", str(pair.mine), _real_git)
    assert fetchstate.last_ok_at("edge", str(pair.mine)) == fetchstate.state("edge")["ok_at"] != want
    bare = tmp_path / "nofetch"
    helpers.git(tmp_path, "init", "-q", str(bare))
    assert fetchstate.last_ok_at("claude", str(bare)) == "" and fetchstate.age_sec("claude", str(bare)) is None
    assert fetchstate.last_ok_at("claude", "/nonexistent/x") == ""


def test_fetch_head_path_is_asked_once_per_folder(pair, tmp_path, monkeypatch):
    """`FETCH_HEAD` 자리는 폴더마다 바뀌지 않는다 — 찾은 자리는 다시 묻지 않고, 못 찾은 폴더는 다음에 다시 묻는다
    (이슈 #20060 판 4 — `/code` 한 번에 12번 묻던 값)."""
    import gitlog
    real, calls = gitlog._run, []
    monkeypatch.setattr(gitlog, "_run", lambda p, *a, **k: calls.append(p) or real(p, *a, **k))
    first = fetchstate._fetch_head(str(pair.mine))
    assert first == os.path.join(str(pair.mine), ".git", "FETCH_HEAD") and len(calls) == 1
    assert fetchstate._fetch_head(str(pair.mine)) == first and len(calls) == 1
    plain = tmp_path / "plain"
    plain.mkdir()
    assert fetchstate._fetch_head(str(plain)) == "" and len(calls) == 2
    helpers.git(tmp_path, "init", "-q", str(plain))
    assert fetchstate._fetch_head(str(plain)) == os.path.join(str(plain), ".git", "FETCH_HEAD") and len(calls) == 3


# ── 상태 글 · 결과 문장 ─────────────────────────────────────────────────────

def test_status_html_three_forms_and_stale_at_600s(monkeypatch):
    t0 = datetime.datetime(2026, 10, 30, 9, 13, 0)
    monkeypatch.setattr(fetchstate, "_now", lambda: t0)
    seen = {}

    def runner(path, *a, **k):
        seen["run"] = fetchstate.status_html("edge")
        seen["run_bare"] = fetchstate.status_html("edge", notes=False)
        return 0, ""
    fetchstate.fetch("edge", "/nonexistent/fake-edge", runner)
    run = seen["run"]
    assert "progress_activity" in run and "origin 에서 받는 중" in run and "끝나면 이 자리에서 바뀐다" in run
    assert "끝나면" not in seen["run_bare"] and "origin 에서 받는 중" in seen["run_bare"]
    assert "마지막 받기 방금(09:13)" in fetchstate.status_html("edge").replace(
        '<span class="fsrel" data-at="2026-10-30T09:13:00">', "").replace("</span>(", "(")
    assert 'class="fsrel" data-at="2026-10-30T09:13:00"' in fetchstate.status_html("edge")
    monkeypatch.setattr(fetchstate, "_now", lambda: t0 + datetime.timedelta(seconds=300))
    five = fetchstate.status_html("edge")
    assert "5분 전" in five and "(09:13)" in five and "오래됨" not in five
    monkeypatch.setattr(fetchstate, "_now", lambda: t0 + datetime.timedelta(seconds=600))
    assert "오래됨" not in fetchstate.status_html("edge")
    monkeypatch.setattr(fetchstate, "_now", lambda: t0 + datetime.timedelta(seconds=601))
    stale = fetchstate.status_html("edge")
    assert "오래됨" in stale and 'class="pill warn"' in stale
    # 실패한 시도 — 「마지막 받기」는 마지막 성공 시각 그대로, 주의 줄이 따로 선다(결정 65)
    fetchstate.fetch("edge", "/nonexistent/fake-edge", lambda p, *a, **k: (128, "fatal: x"))
    fail = fetchstate.status_html("edge")
    assert "origin 에 못 닿았다(오늘 09:23 시도). 아래는 09:13 에 받아 둔 판이다" in fail
    assert "(09:13)" in fail
    assert "못 닿았다" not in fetchstate.status_html("edge", notes=False)


def test_status_html_without_any_fetch_says_so(monkeypatch):
    html = fetchstate.status_html("edge")
    assert "받은 기록이 없다" in html and "origin 에서 받는 중" not in html


def test_parse_fetched():
    assert fetchstate.parse_fetched("edge:12,claude:3") == {"edge": 12, "claude": 3}
    assert fetchstate.parse_fetched("edge:x,nope:3,claude,:4,edge:-1,claude:007") == {"claude": 7}
    assert fetchstate.parse_fetched("") == {} and fetchstate.parse_fetched(None) == {}


def test_sentence_only_when_fetched_no_is_latest_and_per_repo(monkeypatch):
    monkeypatch.setattr(merge_queue, "_git", _fake_git())
    got = fetchstate.fetch_now(["edge", "claude"])
    assert got == {"edge": 1, "claude": 1}
    fetchstate.fetch_now(["edge"])
    fetchstate.fetch_now(["edge"])
    fetched = fetchstate.parse_fetched("edge:2,claude:1")
    assert fetchstate.sentence_html("edge", fetched.get("edge")) == ""     # 그 뒤 또 받았다
    s = fetchstate.sentence_html("claude", fetched.get("claude"))
    assert "받았다 — " in s and "(지금 받기)" in s and "이번 받기로 끝이 바뀐 원격 브랜치는 없다" in s
    assert fetchstate.sentence_html("edge", 3)                             # 마지막 번호면 선다
    assert fetchstate.sentence_html("edge", None) == ""
    fetchstate._reset()                                                    # 콘솔 재시작 흉내
    assert fetchstate.sentence_html("claude", 1) == ""


def test_sentence_after_failed_fetch_is_empty(monkeypatch):
    monkeypatch.setattr(merge_queue, "_git", lambda *a, **k: (128, "fatal: x"))
    n = fetchstate.fetch_now(["edge"])["edge"]
    assert fetchstate.sentence_html("edge", n) == ""                       # 실패는 주의 줄이 말한다


def test_open_fetch_sentence_needs_a_teammate_change(pair):
    fetchstate.fetch("edge", str(pair.mine), _real_git)                   # 아무것도 안 움직임
    assert fetchstate.sentence_html("edge", 1) == ""
    _mine_push(pair, "mine-b", "내 것")
    fetchstate.fetch("edge", str(pair.mine), _real_git)                   # 내 원격만 새로 왔다
    assert fetchstate.result("edge").new == ["origin/mine-b"]
    assert fetchstate.sentence_html("edge", 2) == ""                       # 팀원 브랜치가 없어 안 선다
    helpers.mate_push(pair, "feat-a", {"a.txt": "1"}, "a1")
    fetchstate.fetch("edge", str(pair.mine), _real_git)
    s = fetchstate.sentence_html("edge", 3)
    assert "(열 때 받기)" in s and "이번 받기로 커밋이 온 팀원 브랜치 0개" in s
    assert "처음 받은 팀원 브랜치 1개" in s and ">feat-a</a>" in s
    assert "/code/edge/origin%2Ffeat-a/changes" in s
    helpers.mate_push(pair, "feat-a", {"a.txt": "2"}, "a2")
    _mine_push(pair, "mine-c", "내 것 둘")
    fetchstate.fetch("edge", str(pair.mine), _real_git)
    s = fetchstate.sentence_html("edge", 4)
    assert "이번 받기로 커밋이 온 팀원 브랜치 1개" in s and "처음 받은 팀원 브랜치" not in s
    assert "끝이 바뀐 원격 브랜치: " in s and ">mine-c</a>(내 것)" in s


def test_sentence_names_three_then_rest_count(pair):
    for b in ("f1", "f2", "f3", "f4", "f5"):
        helpers.mate_push(pair, b, {f"{b}.txt": "1"}, b)
    fetchstate.fetch("edge", str(pair.mine), _real_git)
    s = fetchstate.sentence_html("edge", 1)
    assert s.count("</a>") == 3 and "외 2개" in s


def test_sentence_ahead_clause_only_with_count(monkeypatch):
    monkeypatch.setattr(merge_queue, "_git", _fake_git())
    fetchstate.fetch_now(["edge"])
    assert "그 앞 받기들로" not in fetchstate.sentence_html("edge", 1)
    s = fetchstate.sentence_html("edge", 1, ahead_count=3)
    assert "아래 「본 뒤 올라온 것 3개」는 그 앞 받기들로 온 것이다" in s


def test_sentence_never_says_new(pair, monkeypatch):
    texts = []
    helpers.mate_push(pair, "feat-a", {"a.txt": "1"}, "a1")
    fetchstate.fetch("edge", str(pair.mine), _real_git)
    texts.append(fetchstate.sentence_html("edge", 1, ahead_count=2))
    helpers.mate_push(pair, "feat-a", {"a.txt": "2"}, "a2")
    fetchstate.fetch("edge", str(pair.mine), _real_git)
    texts.append(fetchstate.sentence_html("edge", 2))
    monkeypatch.setattr(merge_queue, "_git", _real_git)
    n = fetchstate.fetch_now(["edge"])["edge"]
    texts.append(fetchstate.sentence_html("edge", n, ahead_count=4))
    assert all(texts) and not any("새로" in t for t in texts)
    assert "새로" not in fetchstate.status_html("edge")


# ── origin 에서 지워짐 ──────────────────────────────────────────────────────

def test_gone_unknown_when_ls_remote_fails(tmp_path, monkeypatch):
    """Review Focus 3 — `ls-remote` 를 못 하면 판정하지 않는다(지워졌다고 말하지 않는다)."""
    repo = tmp_path / "solo"
    helpers.git(tmp_path, "init", "-q", str(repo))
    helpers.use_repo(monkeypatch, "edge", str(repo))
    assert fetchstate.gone("edge", "origin/feat-a") is None               # 첫 물음 — 뒤에서 묻는다
    assert _wait(lambda: cache.load(fetchstate._gone_key("edge", "feat-a"), ttl=float("inf")) is not None)
    assert fetchstate.gone("edge", "origin/feat-a") is None               # 실패 값 — 여전히 모른다
    assert fetchstate.gone("nope", "origin/x") is None
    assert fetchstate.gone("edge", "origin/-x") is None and fetchstate.gone("edge", "") is None


def test_gone_true_only_when_ls_remote_answers_empty(pair):
    helpers.mate_push(pair, "feat-a", {"a.txt": "1"}, "a1")
    key = fetchstate._gone_key("edge", "feat-a")
    assert fetchstate.gone("edge", "origin/feat-a") is None
    assert _wait(lambda: cache.load(key, ttl=float("inf")) is not None)
    assert fetchstate.gone("edge", "origin/feat-a") is False
    helpers.git(pair.mate, "push", "-q", "origin", "--delete", "feat-a", author="팀원")
    cache.invalidate(key)
    fetchstate.gone("edge", "feat-a")                                      # `origin/` 없이도 같은 키
    assert _wait(lambda: cache.load(key, ttl=float("inf")) is not None)
    assert fetchstate.gone("edge", "origin/feat-a") is True


# ── 열 때 받기 ──────────────────────────────────────────────────────────────

def test_kick_never_blocks_get(monkeypatch):
    peeks = []
    monkeypatch.setattr(merge_queue, "push_pending_peek", lambda repo: peeks.append(repo) or (None, ""))
    monkeypatch.setattr(merge_queue, "push_pending",
                        lambda *a, **k: pytest.fail("열 때 받기가 GET 에서 동기로 받았다"))
    fetchstate.kick("edge")
    assert peeks == ["edge"]


# ── 주소 ────────────────────────────────────────────────────────────────────

def test_fetch_state_json_shape_and_since_branch(monkeypatch):
    monkeypatch.setattr(merge_queue, "_git", _fake_git())
    monkeypatch.setitem(fetchstate.SCREENS, "o", lambda key, q: {"state_html": f"<b>{key}</b>"})
    with LiveConsole() as c:
        code, h, body = c.request("GET", "/code/fetch-state?repo=edge&screen=o&since=0")
        assert code == 200 and h["content-type"].startswith("application/json")
        assert h.get("cache-control") == "no-store"
        obj = json.loads(body)
        assert set(obj) == {"state", "fetch_no", "ok_at", "tried_at", "err"} and obj["state"] == "none"
        fetchstate.fetch_now(["edge"])
        obj = json.loads(c.request("GET", "/code/fetch-state?repo=edge&screen=o&since=0")[2])
        assert obj["state"] == "ok" and obj["fetch_no"] == 1 and obj["state_html"] == "<b>edge</b>"
        obj = json.loads(c.request("GET", "/code/fetch-state?repo=edge&screen=o&since=1")[2])
        assert "state_html" not in obj
        obj = json.loads(c.request("GET", "/code/fetch-state?repo=edge&screen=zz&since=x")[2])
        assert "state_html" not in obj and obj["fetch_no"] == 1
        assert c.request("GET", "/code/fetch-state?repo=nope&screen=o")[0] == 404
        assert c.request("GET", "/code/fetch-state")[0] == 404


def test_fetch_state_run_carries_no_fragment():
    seen = {}
    fetchstate.SCREENS["_t"] = lambda key, q: {"x": "y"}
    try:
        def runner(path, *a, **k):
            seen["obj"] = fetchstate.state_json({"repo": ["edge"], "screen": ["_t"], "since": ["0"]})
            return 0, ""
        fetchstate.fetch("edge", "/nonexistent/fake-edge", runner)
    finally:
        fetchstate.SCREENS.pop("_t")
    code, obj = seen["obj"]
    assert code == 200 and obj["state"] == "run" and "x" not in obj


def test_post_code_fetch_waits_then_303_with_fetched(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(merge_queue, "_git", _fake_git())
    with LiveConsole() as c:
        code, loc, _ = c.post("/code/fetch", {"repo": "edge", "back": "/o?q=ab"}, token=TOKEN)
        assert (code, loc) == (303, "/o?q=ab&fetched=edge:1")
        assert fetchstate.state("edge")["state"] == "ok"                    # 303 앞에 끝났다
        assert fetchstate.result("edge").how == "now"
        code, loc, _ = c.post("/code/fetch", {"back": "/code?fetched=edge:1&x=1"}, token=TOKEN)
        assert code == 303
        u = urllib.parse.urlsplit(loc)
        assert u.path == "/code" and "x=1" in u.query and u.query.count("fetched=") == 1
        assert fetchstate.parse_fetched(urllib.parse.parse_qs(u.query)["fetched"][0]) == \
            {"edge": 2, "claude": 1}                                         # 저장소 없으면 등록 저장소 모두


def test_post_code_fetch_rejects_bad_token_and_foreign_back(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(merge_queue, "_git", _fake_git())
    with LiveConsole() as c:
        code, _loc, _ = c.post("/code/fetch", {"repo": "edge", "back": "/o"})
        assert code == 403 and fetchstate.state("edge")["fetch_no"] == 0
        code, _loc, _ = c.post("/code/fetch", {"repo": "edge", "back": "/o"}, token="nope")
        assert code == 403 and fetchstate.state("edge")["fetch_no"] == 0
        for bad in ("//evil.example/x", "https://evil.example/", "/o\\..", "/../x", "o", ""):
            code, loc, _ = c.post("/code/fetch", {"repo": "edge", "back": bad}, token=TOKEN)
            assert code == 303 and loc.startswith("/code?fetched=edge:"), (bad, loc)
        code, loc, _ = c.post("/code/fetch", {"repo": "nope", "back": "/o"}, token=TOKEN)
        assert (code, loc) == (303, "/o")                                     # 모르는 저장소 — 받기 0회


# ── 엿보기는 기다리지 않는다(옛 `tests/test_now_side.py` 에서 옮김 — 이슈 #20229) ─────────────────────────────

def test_push_peek_never_fetches(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo: pytest.fail("동기 fetch"))
    monkeypatch.setattr(cache, "_refresh_async", lambda name, fetch: None)
    assert merge_queue.push_pending_peek("claude") == (None, "")


def test_push_peek_reads_cached_value(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo: pytest.fail("동기 fetch"))
    cache.save("merge-push-pending-claude", [4, ""])
    assert merge_queue.push_pending_peek("claude") == (4, "")
