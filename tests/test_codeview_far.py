"""다른 PC 의 워크트리를 여는 `/code`(이슈 #20676 판 5 task 4). 창구와 받기는 대역이고 git 은 진짜다."""
import json
import re
import subprocess
import sys
import time
import types

import pytest

import codeview
import config
import farside
import gather
import livediff
import wtread


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def far(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "a.py").write_text("one\n")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    head = _git(repo, "commit-tree", tree, "-p", base, "-m", "w1")
    _git(repo, "update-ref", "refs/pc/w1/heads/feat", head)
    _git(repo, "update-ref", "refs/heads/feat", head)
    monkeypatch.setattr(config, "MERGE_REPOS", {"demo": {"path": str(repo), "base": "main", "label": "demo"}})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", [str(repo)])
    monkeypatch.setattr(config, "CODE_CACHE_DIR", str(tmp_path / "cache"), raising=False)
    for memo in (codeview._BRANCH_MAP_CACHE, codeview._FAR_TIPS):
        memo.clear()
    w = types.SimpleNamespace(repo=repo, base=base, head=head, asked=[], pulled=[], trees=[], text=b"two\n", away="")

    def tree_of(pc="w1", branch="feat"):
        return wtread.WT(f"{pc}:i1", "/srv/x/i1", str(repo), "main", pc, "demo", branch, w.head)
    w.trees.append(tree_of())
    w.tree_of = tree_of

    def pair(wt):
        w.asked.append("changes")
        if w.away:
            raise livediff.Unknown(w.away)
        out = []
        for view in ("all", "wt"):
            c = wtread.Change("M", "a.py", raw=" M", add="1", dele="1", sig="5:4", src=wtread.Source(w.head))
            c.src.diffs["a.py"] = ("@@ -1 +1 @@\n-one\n+two\n", "")
            c.src.works["a.py"] = (w.text, "", False, 1 << 30)
            out.append(wtread.pack(view, w.base, "기준", w.head, wt.branch, [c], {"a.py"}, 300))
        return tuple(out)
    monkeypatch.setattr(wtread, "far_trees", lambda: wtread.Far({t.slug: t for t in w.trees}, {}))
    monkeypatch.setattr(wtread, "pair", pair)
    monkeypatch.setattr(wtread, "far_changes", lambda wt, view: pair(wt)[view == "wt"])

    def pull(key, pc, branch=None, *, sec=None):
        w.pulled.append((key, pc, branch))
        return w.on_pull() if getattr(w, "on_pull", None) else {}
    monkeypatch.setitem(sys.modules, "gather", types.SimpleNamespace(pull=pull))
    return w


def _get(ref, action="blob/a.py", q=None):
    return codeview.handle(f"/code/demo/{ref.replace('/', '%2F')}/{action}", q or {})


def test_uncommitted_file_of_another_pc(far):
    r = _get("feat")
    assert r.code == 200 and "w1</span> 작업 트리 · 미커밋" in r.body and "two" in r.body
    assert far.asked == ["changes"] and not far.pulled


def test_a_head_the_hub_lacks_is_pulled_first(far):
    tree = _git(far.repo, "rev-parse", "HEAD^{tree}")
    old = far.head
    env_repo = far.repo.parent / "w"
    subprocess.run(["git", "clone", "-q", str(far.repo), str(env_repo)], check=True)
    far.head = _git(env_repo, "commit-tree", tree, "-p", far.base, "-m", "w1 새 커밋")

    def bring():
        _git(far.repo, "fetch", "-q", str(env_repo), far.head)
        for name in ("refs/pc/w1/heads/feat", "refs/heads/feat"):
            _git(far.repo, "update-ref", name, far.head)
        return {}
    far.on_pull = bring
    r = _get("feat")
    assert far.pulled == [("demo", "w1", "feat")] and far.head[:10] in r.body and old[:10] not in r.body


def test_a_name_taken_on_the_hub_opens_by_the_pc_ref(far):
    _git(far.repo, "update-ref", "refs/heads/feat", far.base)
    codeview._FAR_TIPS.clear()
    assert codeview.far_name(far.trees[0]) == "refs/pc/w1/heads/feat"
    plain = _get("feat")
    assert "작업 트리 · 미커밋" not in plain.body and "refs/pc/w1/heads/feat" in plain.body
    assert "w1</span> 작업 트리 · 미커밋" in _get("refs/pc/w1/heads/feat").body


def test_two_pcs_fall_back_to_the_commit_and_are_named(far):
    far.trees.append(far.tree_of("w2"))
    r = _get("feat")
    assert "이 브랜치가 w1, w2 에 함께 펴져 있다" in r.body and not far.asked
    assert "w2:i1" in _get("feat", "changes").body


def test_an_unreachable_pc_is_unknown_not_clean(far):
    far.away = "w1 에 안 닿는다"
    card = _get("feat", "changes").body
    assert "미커밋 — 모름" in card and "미커밋 변경 없음" not in card
    assert json.loads(_get("feat", q={"wtfp": ["f"]}).body) == {"away": "w1"}


def test_the_page_and_the_poll_agree(far):
    fp = json.loads(_get("feat", q={"wtfp": ["f"]}).body)["fp"]
    fpt = json.loads(_get("feat", q={"wtfp": ["t"]}).body)["fp"]
    body = _get("feat").body
    assert f'data-wtfp0="{fp}"' in body and f'data-wttfp0="{fpt}"' in body


# ── 워크트리 목록을 모르는 PC ─────────────────────────────────────────────────

WHY = "w1 에서 워크트리 목록이 아직 안 왔다"


@pytest.fixture
def lost(far, monkeypatch):
    far.trees.clear()
    far.lost = {"w1": WHY}
    monkeypatch.setattr(wtread, "far_trees", lambda: wtread.Far({t.slug: t for t in far.trees}, far.lost))
    return far


@pytest.mark.parametrize("ref", ["feat", "refs/pc/w1/heads/feat"])
@pytest.mark.parametrize("who", ["w1", ""])
def test_an_unknown_list_is_not_a_clean_branch(lost, ref, who):
    lost.lost = {who: WHY}
    card = _get(ref, "changes").body
    assert "미커밋 — 모름" in card and WHY in card and "w1" in card
    for action in ("blob/a.py", "tree"):
        assert "w1 의 커밋 안 한 것은 모른다" in (body := _get(ref, action).body) and WHY in body
    assert "못 가렸다" in _get(ref, "blob/new.py").body
    assert json.loads(_get(ref, q={"wtfp": ["f"]}).body) == {"away": "w1"}           # 404 면 열린 화면이 「지워졌다」로 읽는다
    assert WHY in codeview.handle("/code", {}).body


def test_an_unknown_list_touches_only_what_that_pc_may_hold(lost):
    _git(lost.repo, "update-ref", "refs/pc/w1/heads/main", lost.base)
    _git(lost.repo, "update-ref", "refs/heads/mine", lost.base)
    codeview._FAR_TIPS.clear()
    for ref in ("mine", "main", lost.base):
        for action in ("blob/a.py", "changes"):
            assert WHY not in _get(ref, action).body
    assert WHY not in _get("feat", q={"wt": ["0"]}).body
    gone = _get("nowhere", "changes")
    assert gone.code == 404 and WHY in gone.body


def test_another_holder_stays_beside_the_unknown_one(lost):
    lost.trees.append(lost.tree_of("w2"))
    _git(lost.repo, "update-ref", "refs/pc/w2/heads/feat", lost.head)
    codeview._FAR_TIPS.clear()
    body = _get("feat", "changes").body
    assert "미커밋 — 워크트리 w2:i1" in body and "미커밋 — 모름" in body and WHY in body


# ── 화면이 기다리는 시간 ──────────────────────────────────────────────────────

REAL = wtread.pair, wtread.far_changes


@pytest.fixture
def slow(far, tmp_path, monkeypatch):
    """창구가 `far.lag` 초 뒤에 관제소에 없는 HEAD 를 답하고, 받기는 진짜다. 화면의 몫(`wtread.spent`)이 보는 시계는 가짜라 `far.lag` 와
    `far.clock` 으로만 간다 — 부하가 시험을 흔들지 않는다. `far.gave` 는 받기에, `far.locks` 는 그 잠금에 건넨 초다."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "home"))
    far.lag, far.waits, far.gave, far.locks, far.clock = 0.0, [], [], [], 0.0
    far.told = "f" * 40
    monkeypatch.setattr(wtread, "time", types.SimpleNamespace(monotonic=lambda: far.clock, time=time.time, sleep=time.sleep))
    pull, lock = gather.pull, gather._lock

    def spy_pull(key, pc, branch=None, *, sec=None):
        far.gave.append(sec)
        return pull(key, pc, branch, sec=sec)

    def spy_lock(name, sec, *a):
        far.locks.append(sec)
        return lock(name, sec, *a)
    monkeypatch.setattr(gather, "pull", spy_pull)
    monkeypatch.setattr(gather, "_lock", spy_lock)

    def ask(pc, do, args, *, timeout):
        far.waits.append((do, timeout))
        far.clock += min(far.lag, timeout)
        if far.lag >= timeout:
            raise farside.Away(f"{pc} 의 창구가 {timeout:g}초 안에 다 보내지 못했다")
        assert do == "changes"
        views = {v: {"base": far.base, "err": "", "rows": [], "status": []} for v in ("all", "wt")}
        return {}, json.dumps({"head": far.told, "branch": "feat", "views": views}).encode()
    monkeypatch.setattr(farside, "ask", ask)
    monkeypatch.setattr(wtread, "pair", REAL[0])
    monkeypatch.setattr(wtread, "far_changes", REAL[1])
    monkeypatch.setitem(sys.modules, "gather", gather)
    monkeypatch.setattr(gather, "_repo", lambda key: gather.Repo(**{**dict.fromkeys(gather.Repo._fields, ""), "path": str(far.repo),
                                                                   "base": "main"}))
    return far


@pytest.mark.parametrize("action", ["blob/a.py", "tree", "changes"])
def test_a_busy_fetch_lock_costs_the_page_its_three_seconds_at_most(slow, action):
    """앞의 물음이 쓴 시간까지 합쳐서다. 커밋본이 서고 못 받은 커밋을 말하며, 없는 커밋의 바뀐 것을 겹치지 않는다."""
    slow.lag = 1.2
    with gather._lock("demo", 1):
        slow.locks.clear()
        r = _get("feat", action)
    left = wtread.SCREEN_SEC - 1.2
    assert slow.gave == [pytest.approx(left)] and slow.locks and max(slow.locks) <= left + 1e-6
    assert r.code == 200 and f"w1 의 커밋 {slow.told[:10]} 을 아직 못 받았다" in r.body and "w1</span> 작업 트리" not in r.body


def test_an_unfetched_branch_waits_no_longer(slow):
    for name in ("refs/heads/feat", "refs/pc/w1/heads/feat"):
        _git(slow.repo, "update-ref", "-d", name)
    codeview._FAR_TIPS.clear()
    with gather._lock("demo", 1):
        slow.locks.clear()
        r = _get("feat")
    assert slow.gave == [pytest.approx(wtread.SCREEN_SEC)] and slow.locks and max(slow.locks) <= wtread.SCREEN_SEC + 1e-6
    assert r.code == 404 and "아직 못 받았다" in r.body and not slow.waits


@pytest.mark.parametrize("lag", [1.2, 3.0])
def test_the_redirect_goes_on_with_what_is_left(slow, monkeypatch, lag):
    """이름이 옛 `refs/pc` 에만 있고 받기가 지면, 302 를 따라온 요청은 남은 몫만 쓴다. 그다음 요청은 새 몫이다."""
    _git(slow.repo, "update-ref", "-d", "refs/heads/feat")
    codeview._FAR_TIPS.clear()
    codeview._CARRY.clear()

    def pull(key, pc, branch=None, *, sec=None):
        slow.clock += min(lag, sec)
        raise farside.Away(f"{pc} 에 안 닿는다")
    monkeypatch.setattr(gather, "pull", pull)
    slow.lag = 5.0
    moved = _get("feat")
    assert moved.code == 302 and not slow.waits
    to = dict(moved.headers)["Location"]
    body = re.sub(r"(?s)<script\b.*?</script>", "", codeview.handle(to, {}).body)
    assert [s for _do, s in slow.waits] == ([pytest.approx(wtread.SCREEN_SEC - lag)] if lag < wtread.SCREEN_SEC else [])
    assert wtread.SLOW in body and "안 닿는다" not in body and "못 읽었다" not in body
    slow.waits.clear()
    codeview.handle(to, {})
    assert slow.waits[0][1] == pytest.approx(wtread.SCREEN_SEC)


def test_a_slow_second_question_is_called_slow(slow):
    """몫이 줄인 시한에 걸려 진 것만 「오래 걸린다」다 — 첫 물음이 제 시한을 다 쓴 것은 창구가 말한 그대로다."""
    wtread.page_waits(wtread.SCREEN_SEC)
    wt, slow.lag = slow.trees[0], 2.0
    try:
        wtread._ask(wt, "changes", {})
        with pytest.raises(farside.Away, match=wtread.SLOW):
            wtread._ask(wt, "changes", {})
        wtread.page_waits(wtread.SCREEN_SEC)
        slow.lag = 3.0
        with pytest.raises(farside.Away, match="다 보내지 못했다"):
            wtread._ask(wt, "changes", {})
    finally:
        wtread.page_waits(None)


def test_a_page_asks_a_slow_pc_no_longer_than_its_share(slow, monkeypatch):
    """갈림점이 달라 두 번 묻는 때도 합쳐서 3초다. 몫은 요청마다 새것이고 화면 밖의 물음에는 안 걸린다."""
    slow.told, slow.lag = slow.base, 2.0
    monkeypatch.setattr(wtread, "_fork", lambda wt, tip, head: "e" * 40 if head == slow.told else slow.base)
    for _ in range(2):
        slow.waits.clear()
        _get("feat")
        assert [s for _do, s in slow.waits] == [pytest.approx(wtread.SCREEN_SEC), pytest.approx(wtread.SCREEN_SEC - 2.0)]
    with wtread.spent(30) as sec:
        assert sec == 30
