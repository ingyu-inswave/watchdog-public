"""codecache — ref 스냅샷 캐시(이슈 #341).

지키는 것. ① 키는 sha 라 같은 sha 는 두 번 풀지 않는다. ② 반쯤 풀린 트리는
검색 대상이 아니다(`.tmp` → rename 원자성). ③ lock 이 잡혀 있으면 기다리지
않고 Pending 을 낸다, 죽은 lock 은 지운다. ④ 제외 파일은 트리엔 없지만
`.files` 엔 있다 — "없는 파일" 과 "안 푼 파일" 을 가른다. ⑤ 심볼 색인도 같은
트랜잭션 안이라 완성된 스냅샷엔 늘 있다 — 옛 스냅샷만 `symbols=None`(이슈 #346).
"""
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codecache  # noqa: E402
import config  # noqa: E402
import gitlog  # noqa: E402
import symbols  # noqa: E402
from test_symbols import _fake_rg  # noqa: E402

# git 시험 저장소 부품은 `helpers` 로 옮겼다(이슈 #20059). 이 이름들을 import 해 가는 시험이 여럿이라 그대로 다시 낸다.
from helpers import GIT_TEST_ENV as _ENV, git_tester as _g, git_commit as _commit  # noqa: E402,F401


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """main 에 2커밋: src/A.java·doc/r.md·img/x.png(제외 대상)·agent-win/a.cs(제외 dir)."""
    path = tmp_path / "repo"
    path.mkdir()
    _g(path, "init", "-q", "-b", "main")
    s1 = _commit(path, "first", **{"src/A.java": "class A { int getName() { return 1; } }\n",
                                   "doc/r.md": "# 제목\n\n- 개요\n",
                                   "img/x.png": b"\x89PNG\x00\x00",
                                   "agent-win/a.cs": "class C {}\n"})
    s2 = _commit(path, "second", **{"src/A.java": "class A { int getName() { return 2; } }\n"})
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(path))
    return path, [s1, s2]


def test_snapshot_dir_named_by_sha_and_files_list_is_full(repo):
    path, (s1, s2) = repo
    snap = codecache.snapshot("edge", s2)
    assert isinstance(snap, codecache.Snap)
    assert snap.root == codecache.sha_dir("edge", s2)
    assert os.path.basename(snap.root) == s2
    assert os.path.exists(os.path.join(snap.root, "src", "A.java"))
    # 제외 파일·디렉터리는 트리에 없다
    assert not os.path.exists(os.path.join(snap.root, "img", "x.png"))
    assert not os.path.exists(os.path.join(snap.root, "agent-win"))
    # 그러나 목록엔 있다 — "없는 파일" 과 "안 푼 파일" 을 가르는 정본
    assert "img/x.png" in snap.fileset and "agent-win/a.cs" in snap.fileset
    assert snap.files == sorted(snap.files) or len(snap.files) == 4


def test_second_call_does_not_archive_again(repo, monkeypatch):
    path, (s1, s2) = repo
    codecache.snapshot("edge", s2)
    calls = []
    real = subprocess.Popen

    def spy(args, *a, **k):
        calls.append(args[:3])
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    snap = codecache.snapshot("edge", s2)
    assert isinstance(snap, codecache.Snap)
    assert not [c for c in calls if "archive" in c]


def test_bad_sha_raises_without_git(repo, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("git 이 호출됐다")
    monkeypatch.setattr(codecache.subprocess, "Popen", boom)
    monkeypatch.setattr(gitlog.subprocess, "run", boom)
    for bad in ("main", "abc", "-rf", "x" * 40, ""):
        with pytest.raises(ValueError):
            codecache.snapshot("edge", bad)


def test_lock_means_pending_and_stale_lock_is_cleared(repo, monkeypatch):
    path, (s1, s2) = repo
    d = codecache.sha_dir("edge", s2)
    os.makedirs(os.path.dirname(d), exist_ok=True)
    lock = d + ".lock"
    open(lock, "w").close()
    got = codecache.snapshot("edge", s2)
    assert isinstance(got, codecache.Pending)
    assert not os.path.isdir(d)
    # 죽은 lock(10분 넘음) 은 지우고 만든다
    old = time.time() - config.CODE_LOCK_STALE_SEC - 1
    os.utime(lock, (old, old))
    got = codecache.snapshot("edge", s2)
    assert isinstance(got, codecache.Snap)
    assert not os.path.exists(lock)


def test_stale_lock_recreate_race_loses_to_pending(repo, monkeypatch):
    """죽은 lock 을 지운 뒤 재생성이 경합에서 지면(다른 요청이 먼저 새 lock 을
    잡았다) 이 요청은 Pending 으로 물러난다 — 스레드 없이 두 번째 `os.open` 만
    한 번 실패하도록 몽키패치해 결정적으로 재현한다. `.tmp` 도 안 만들고
    `git archive` 도 안 탄다(진 쪽은 추출하지 않는다)."""
    path, (s1, s2) = repo
    d = codecache.sha_dir("edge", s2)
    os.makedirs(os.path.dirname(d), exist_ok=True)
    lock = d + ".lock"
    open(lock, "w").close()
    old = time.time() - config.CODE_LOCK_STALE_SEC - 1
    os.utime(lock, (old, old))

    real_open = codecache.os.open
    calls = {"n": 0}

    def flaky_open(path_, flags, *a, **k):
        if path_ == lock:
            calls["n"] += 1
            if calls["n"] == 2:          # 1번째=원래 lock 감지(자연 실패), 2번째=재생성
                raise FileExistsError()
        return real_open(path_, flags, *a, **k)
    monkeypatch.setattr(codecache.os, "open", flaky_open)

    popen_calls = []
    real_popen = subprocess.Popen

    def spy(args, *a, **k):
        popen_calls.append(args[:3])
        return real_popen(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)

    got = codecache.snapshot("edge", s2)
    assert isinstance(got, codecache.Pending)
    assert not os.path.exists(d + ".tmp")
    assert not [c for c in popen_calls if "archive" in c]


def test_half_extracted_tmp_is_not_a_snapshot(repo):
    path, (s1, s2) = repo
    d = codecache.sha_dir("edge", s2)
    os.makedirs(d + ".tmp/src")
    assert codecache.load("edge", s2) is None
    snap = codecache.snapshot("edge", s2)          # tmp 를 버리고 새로 만든다
    assert isinstance(snap, codecache.Snap)
    assert not os.path.exists(d + ".tmp")


def test_evict_keeps_max_and_drops_oldest_access(repo, monkeypatch):
    path, (s1, s2) = repo
    monkeypatch.setattr(config, "CODE_SNAPSHOT_MAX_PER_REPO", 1)
    a = codecache.snapshot("edge", s1)
    t0 = time.time() - 100
    os.utime(a.root, (t0, t0))
    b = codecache.snapshot("edge", s2)              # 생성 꼬리에서 뒤쪽 지우기를 건다
    _settle()
    assert not os.path.isdir(a.root)
    assert os.path.isdir(b.root)


def _settle():
    """뒤쪽 풀기·지우기 스레드가 끝날 때까지."""
    for t in threading.enumerate():
        if t.name.startswith("code-snap-"):
            t.join(20)


def test_glance_lists_files_without_unpacking_and_build_soon_fills(repo):
    path, (s1, s2) = repo
    snap = codecache.glance("edge", s2)
    assert snap.light and not os.path.exists(snap.root)
    codecache.build_soon("edge", s2)
    codecache.build_soon("edge", s2)                # 두 번 걸어도 하나다
    _settle()
    full = codecache.glance("edge", s2)
    assert not full.light and full.symbols and full.files == snap.files and full.fileset == snap.fileset
    assert codecache.build_error("edge", s2) is None
    with pytest.raises(ValueError):
        codecache.glance("edge", "main")


def test_build_soon_keeps_the_reason_until_the_next_try(repo, monkeypatch):
    path, (s1, s2) = repo
    monkeypatch.setattr(codecache, "_pipe", lambda *_a, **_k: (_ for _ in ()).throw(gitlog.GitError("안 풀린다")))
    codecache.build_soon("edge", s2)
    _settle()
    assert "안 풀린다" in codecache.build_error("edge", s2) and codecache.glance("edge", s2).light
    assert not os.path.exists(codecache.sha_dir("edge", s2) + ".lock")


def test_evict_ttl(repo, monkeypatch):
    path, (s1, s2) = repo
    a = codecache.snapshot("edge", s1)
    _settle()                                       # 생성 꼬리의 뒤쪽 지우기가 묵힌 판을 먼저 지우면 아래 `gone` 이 빈다
    old = time.time() - config.CODE_SNAPSHOT_TTL_SEC - 1
    os.utime(a.root, (old, old))
    gone = codecache.evict()
    assert a.root in gone and not os.path.isdir(a.root)


def _fake_snap(repo_key, seed, age=0):
    """SHA40 이름의 가짜 스냅샷 하나. **이름이 40자 16진이어야 한다** — `evict`
    는 그 이름만 스냅샷으로 세므로 `e0` 같은 이름으로 만들면 어떤 구현이든
    아무 것도 안 지워 그물이 헛돈다(빈 통과)."""
    d = os.path.join(config.CODE_CACHE_ROOT, repo_key, f"{seed:040x}")
    os.makedirs(d)
    t = time.time() - age
    os.utime(d, (t, t))
    return d


def _snap_names(repo_key):
    d = os.path.join(config.CODE_CACHE_ROOT, repo_key)
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def test_evict_counts_per_repo():
    """상한이 저장소 합산이면 횡단 검색이 두 저장소를 서로 축출한다 — 저장소마다
    상한을 채워도 어느 쪽도 안 잘려야 한다."""
    n = config.CODE_SNAPSHOT_MAX_PER_REPO
    for i in range(n):
        _fake_snap("edge", i, age=100 - i)
    for i in range(n):
        _fake_snap("claude", 1000 + i, age=100 - i)
    codecache.evict()
    assert len(_snap_names("edge")) == n
    assert len(_snap_names("claude")) == n


def test_evict_trims_within_one_repo_only():
    """한 저장소가 넘치면 그 저장소 안에서만 오래된 것부터 잘린다 — 옆 저장소의
    더 오래된 스냅샷은 희생자가 아니다."""
    n = config.CODE_SNAPSHOT_MAX_PER_REPO
    for i in range(n + 3):
        _fake_snap("edge", i, age=100 - i)
    _fake_snap("claude", 999, age=200)          # 전체에서 가장 오래됐다
    codecache.evict()
    assert len(_snap_names("edge")) == n
    assert _snap_names("claude") == [f"{999:040x}"]


def test_evict_ignores_names_that_are_not_a_sha():
    """`<sha>.tmp`(만드는 중)·엉뚱한 이름은 스냅샷이 아니다 — 이름 걸름이 빠지면
    TTL 이 지난 `.tmp` 를 스냅샷으로 보고 지워, 풀리는 중인 트리가 사라진다."""
    for i in range(2):
        _fake_snap("edge", i, age=10)
    old = time.time() - config.CODE_SNAPSHOT_TTL_SEC - 1
    for name in (f"{500:040x}.tmp", "junk"):
        d = os.path.join(config.CODE_CACHE_ROOT, "edge", name)
        os.makedirs(d)
        os.utime(d, (old, old))
    gone = codecache.evict()
    assert gone == []
    assert os.path.isdir(os.path.join(config.CODE_CACHE_ROOT, "edge", f"{500:040x}.tmp"))
    assert os.path.isdir(os.path.join(config.CODE_CACHE_ROOT, "edge", "junk"))


def _fake_preview(repo_key, seed):
    """같은 키(`<저장소>/<sha>`)의 미리보기 캐시 한 칸 — 재생성한 wpack 이 사는 자리."""
    d = os.path.join(config.CODE_PREVIEW_ROOT, repo_key, f"{seed:040x}")
    os.makedirs(os.path.join(d, "setting"))
    with open(os.path.join(d, "setting", "auditLog.js"), "w") as f:
        f.write("/*amd /setting/auditLog.xml 1 x */\ndefine({})")
    return d


def test_evict_drops_preview_cache_too():
    """스냅샷을 지우면 같은 sha 의 미리보기 캐시도 함께 간다(이슈 #380 Task 15).

    안 지우면 재생성한 wpack 이 **영영** 남는다 — 그 캐시는 스냅샷 밖(`~/.watchdog/
    code-preview`)에 있어 상한·TTL 을 하나도 안 받고, 근거가 될 스냅샷이 사라진
    뒤에도 계속 자란다.

    반환값은 **스냅샷 디렉터리 목록 그대로**여야 한다 — 미리보기 칸까지 섞으면
    `gone` 을 세는 기존 계약(`test_evict_ttl`·`test_evict_ignores_names_…`)이
    조용히 뜻을 바꾼다."""
    live, dead = 1, 2
    _fake_snap("edge", live, age=10)
    d_dead = _fake_snap("edge", dead, age=config.CODE_SNAPSHOT_TTL_SEC + 1)
    p_live, p_dead = _fake_preview("edge", live), _fake_preview("edge", dead)
    gone = codecache.evict()
    assert gone == [d_dead]                     # 목록엔 스냅샷만 담긴다
    assert not os.path.exists(p_dead)
    assert os.path.isdir(p_live)                # 산 스냅샷의 캐시는 안 건드린다


def test_archive_failure_is_giterror_and_leaves_nothing(repo, monkeypatch):
    path, (s1, s2) = repo
    real = subprocess.Popen

    def broken(args, *a, **k):
        if "archive" in args:
            args = ["git", "-C", str(path), "archive", "0" * 40]   # 없는 객체
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", broken)
    with pytest.raises(gitlog.GitError):
        codecache.snapshot("edge", s2)
    d = codecache.sha_dir("edge", s2)
    assert not os.path.exists(d) and not os.path.exists(d + ".tmp") \
        and not os.path.exists(d + ".lock")


@pytest.fixture
def snap(repo):
    path, (s1, s2) = repo
    _commit(path, "third", **{
        "src/B.java": "String x = \"axb\";\nString y = \"a.b\";\n-rf here\n"
                      + "".join(f"hit {i}\n" for i in range(10)),
        "src/C.txt": "".join(f"HIT line {i}\n" for i in range(400)),
        "src/Sse/SseScheduler.java": "class SseScheduler {}\n",
        "src/weird:name.txt": "hello world\n",
        ".github/workflows/ci.yml": "name: HIDDEN_CI_TOKEN_9f21\n"})
    sha = _g(path, "rev-parse", "HEAD")
    return codecache.snapshot("edge", sha)


def test_grep_fixed_string_is_literal(snap):
    r = codecache.grep(snap, "a.b")
    assert r.error is None
    assert [(p, n) for p, n, _t, _sp in r.hits] == [("src/B.java", 2)]


def test_grep_regex_mode(snap):
    r = codecache.grep(snap, "a.b", regex=True)
    assert {(p, n) for p, n, _t, _sp in r.hits} == {("src/B.java", 1), ("src/B.java", 2)}


def test_grep_leading_dash_is_a_query_not_an_option(snap):
    r = codecache.grep(snap, "-rf")
    assert r.error is None and [(p, n) for p, n, _t, _sp in r.hits] == [("src/B.java", 3)]


def test_grep_hidden_tracked_dirs_are_searched(snap):
    """`.github/` 는 git 이 추적하는 dot 디렉터리다 — `--hidden` 없이는 rg 가
    건너뛰어 "파일은 있다(`path_hits`)·매치는 없다(`grep`)" 가 동시에 뜬다."""
    r = codecache.grep(snap, "HIDDEN_CI_TOKEN_9f21")
    assert r.error is None
    assert [(p, n) for p, n, _t, _sp in r.hits] == [(".github/workflows/ci.yml", 1)]


def test_grep_argv_has_hidden_and_files_marker_glob(snap, monkeypatch):
    """`.files` 는 NUL 바이트가 섞여 rg 가 이진으로 보고 우연히 걸러낼 수도
    있다 — 그 우연에 기대지 않고 argv 자체가 `--hidden`·`-g '!/.files'` 를
    담는지 직접 잰다(같은 패턴: pick 의 `-S` argv 검사). 결정성 계약의
    `--json`·`--sort path` 도 같은 자리에서 잰다 — 옛 `--null` 파서는 JSON 이
    경로를 자기 필드로 담으면서 사라졌다."""
    argv = []
    real = codecache.subprocess.Popen

    def spy(args, *a, **k):
        argv.extend(args)
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    codecache.grep(snap, "src/")
    assert "--hidden" in argv
    assert "!/.files" in argv
    assert argv[argv.index("-g") + 1] == "!/.files"
    assert "--json" in argv
    assert argv[argv.index("--sort") + 1] == "path"
    assert "--null" not in argv


def test_grep_path_with_colon_is_not_dropped(snap):
    """경로 안의 `:`(`src/weird:name.txt`)를 행 번호 자리로 오인해 히트를 통째로
    버리던 결함의 그물 — `--json` 은 경로를 자기 필드로 담으므로 `:` 가 파서에
    닿을 길이 없다. 4-원소 튜플(spans 포함)까지 그대로 잰다."""
    r = codecache.grep(snap, "hello")
    assert r.error is None
    assert r.hits == [("src/weird:name.txt", 1, "hello world", ((0, 5),))]


class _FakeStream:
    """Popen.stdout/stderr 대역 — 실제 파이프처럼 순회·read·close 만 지원."""

    def __init__(self, lines=(), data=b""):
        self._lines = list(lines)
        self._data = data
        self.closed = False

    def __iter__(self):
        return iter(self._lines)

    def read(self):
        return self._data

    def close(self):
        self.closed = True


class _FakeTimeoutProc:
    """`p.wait(timeout=...)` 가 첫 호출에서 TimeoutExpired 를 내고, kill 뒤
    두 번째 호출에서 정상 반환한다 — kill 만 하고 안 거두는 결함을 결정적으로
    잡는다(`p.wait()` 가 kill 뒤에도 불려야 통과)."""

    def __init__(self):
        self.stdout = _FakeStream()
        self.stderr = _FakeStream()
        self.calls = []

    def kill(self):
        self.calls.append("kill")

    def wait(self, timeout=None):
        self.calls.append("wait")
        if self.calls.count("wait") == 1:
            raise subprocess.TimeoutExpired(cmd="rg", timeout=timeout)
        return 0


def test_grep_timeout_kills_and_reaps(snap, monkeypatch):
    fake = _FakeTimeoutProc()
    monkeypatch.setattr(codecache.subprocess, "Popen", lambda *a, **k: fake)
    r = codecache.grep(snap, "hello")
    assert r.truncated is True
    assert r.error and "60초" in r.error
    assert fake.calls == ["wait", "kill", "wait"]     # kill 뒤에 반드시 reap


def test_grep_per_file_cap_and_total_cap(snap):
    r = codecache.grep(snap, "hit")                  # smart-case: 소문자 → 대소문자 무시
    per = {}
    for p, _n, _t, _sp in r.hits:
        per[p] = per.get(p, 0) + 1
    assert max(per.values()) <= codecache.HITS_PER_FILE
    r2 = codecache.grep(snap, "HIT", per_file=1000, max_lines=50)
    assert len(r2.hits) == 50 and r2.truncated


def test_grep_regex_error_is_reported_not_raised(snap):
    r = codecache.grep(snap, "(", regex=True)
    assert r.error and "정규식" in r.error and r.hits == []


def test_grep_missing_rg_is_confessed(snap, monkeypatch):
    monkeypatch.setattr(codecache, "RG", "/nonexistent/rg")
    r = codecache.grep(snap, "hit")
    assert r.error and "rg" in r.error


def test_grep_empty_or_too_long_query(snap):
    assert codecache.grep(snap, "").hits == []
    assert codecache.grep(snap, "x" * 201).error


def test_path_hits_case_insensitive_and_capped(snap):
    assert codecache.path_hits(snap, "ssesched") == ["src/Sse/SseScheduler.java"]
    assert len(codecache.path_hits(snap, "", limit=2)) == 0
    assert len(codecache.path_hits(snap, "src", limit=2)) == 2


def test_mark_escapes_and_marks():
    assert codecache.mark("a<b> getName()", "getname", regex=False) == \
        "a&lt;b&gt; <mark>getName</mark>()"
    assert codecache.mark("Ab ab", "A", regex=False) == "<mark>A</mark>b ab"   # 대문자 → 구분
    # 정규식 모드는 마크를 안 낸다 — escape 만(파이썬 re 재실행 자체를 안 한다)
    assert codecache.mark("x1 y2", r"[a-z]\d", regex=True) == "x1 y2"
    assert codecache.mark("x", "(", regex=True) == "x"                          # 오류면 마크 없이


def test_mark_regex_mode_never_runs_python_re_catastrophic_backtracking():
    """`(a+)+$` 는 파이썬 `re` 로 돌리면 지수 시간(사실상 무한)이다 — regex 모드가
    사용자 패턴을 파이썬 `re` 로 재실행하지 않는다면(그냥 escape) 이 호출은
    즉시 끝난다. 타임아웃 없이 도달하는 것 자체가 증적이다."""
    text = "a" * 40 + "b"
    assert codecache.mark(text, "(a+)+$", True) == text


# ── Task 10: spans 로 마크 · 매치 중심 스니펫 ───────────────────────────────

def test_mark_with_spans_marks_regex_mode_without_python_re():
    """정규식 모드도 rg 가 준 spans 로 마크한다 — 사용자 패턴을 파이썬 `re` 로
    재실행하지 않는다. `(a+)+$` 가 즉시 끝나는 것 자체가 증적."""
    assert codecache.mark("x1 y2", r"[a-z]\d", True, spans=((0, 2), (3, 5))) == \
        "<mark>x1</mark> <mark>y2</mark>"
    text = "a" * 40 + "b"
    assert codecache.mark(text, "(a+)+$", True, spans=()) == text
    # spans 를 주면 고정 문자열 모드도 spans 가 이긴다 — escape 는 조각마다
    assert codecache.mark("a<b> x", "x", False, spans=((5, 6),)) == "a&lt;b&gt; <mark>x</mark>"
    # spans 없이는 옛 동작 그대로(정규식 모드는 escape 만)
    assert codecache.mark("x1 y2", r"[a-z]\d", True) == "x1 y2"


def test_snippet_centers_first_match_and_shifts_spans():
    text = "x" * 200 + " needle7 " + "y" * 400
    s = text.index("needle7")
    snip, spans = codecache.snippet(text, ((s, s + 7),))
    assert snip.startswith("…" + "x" * 39 + " needle7 ")     # 앞 40글자 = x 39 + 공백
    assert snip.endswith("…") and len(snip) == 1 + codecache.SNIP_WIDTH + 1
    (a, b), = spans
    assert snip[a:b] == "needle7"
    # 짧은 줄은 손대지 않는다
    assert codecache.snippet("ab needle7", ((3, 10),)) == ("ab needle7", ((3, 10),))


def test_snippet_lead_counts_columns_not_characters():
    """한글은 폰 monospace 에서 2칸을 먹는다 — 글자 수로 40 을 남기면 스니펫 머리가
    폰 폭(`.hit` 344px)을 넘어 매치가 화면 밖에서 시작한다(2026-09-05 라이브 실측
    markLeft 386·401px, spec §6-5 FAIL). 칸으로 세면 한글은 20글자만 남는다."""
    text = "가" * 60 + " needle7 " + "y" * 40
    s = text.index("needle7")
    snip, spans = codecache.snippet(text, ((s, s + 7),))
    assert snip.startswith("…" + "가" * 19 + " needle7 ")   # 40칸 = 한글 19 + 공백 1
    (a, b), = spans
    assert snip[a:b] == "needle7"
    # ASCII 는 예전 그대로 40글자 — 칸 수와 글자 수가 같다
    ascii_text = "x" * 60 + " needle7 " + "y" * 40
    a = ascii_text.index("needle7")
    assert codecache.snippet(ascii_text, ((a, a + 7),))[0].startswith("…" + "x" * 39 + " needle7 ")


def test_snippet_shifts_spans_by_trimmed_leading_whitespace(repo):
    """R19 — spans 는 `rstrip("\\n")` 만 한 원문 기준이다. 앞 공백을 지우면 그만큼
    옮겨야 한글이 앞에 있는 줄에서도 마크가 제자리다."""
    path, _shas = repo
    s3 = _commit(path, "kr", **{"k/K.java": "        // 수신자 해석 emitter 를 본다\n"})
    snap = codecache.snapshot("edge", s3)
    res = codecache.grep(snap, "emitter")
    _p, _n, text, spans = res.hits[0]
    snip, sp2 = codecache.snippet(text, spans)
    assert snip == "// 수신자 해석 emitter 를 본다"
    (a, b), = sp2
    assert snip[a:b] == "emitter"
    assert codecache.mark(snip, "emitter", False, spans=sp2) == \
        "// 수신자 해석 <mark>emitter</mark> 를 본다"


def test_snapshot_writes_symbol_index_inside_transaction(repo):
    """색인은 rename 전에 써야 한다 — 완성된 스냅샷엔 항상 있다."""
    path, (s1, s2) = repo
    snap = codecache.snapshot("edge", s2)
    assert isinstance(snap, codecache.Snap)
    assert snap.symbols is not None
    assert os.path.exists(snap.symbols)
    body = open(snap.symbols, encoding="utf-8").read()
    assert "A\x1fT\x1fsrc/A.java" in body      # 픽스처의 class A


def test_old_snapshot_without_index_still_loads(repo):
    """이 판 이전에 만들어진 스냅샷 10개가 그대로 살아 있어야 한다."""
    path, (s1, s2) = repo
    snap = codecache.snapshot("edge", s2)
    os.unlink(snap.symbols)
    again = codecache.load("edge", s2)
    assert isinstance(again, codecache.Snap)
    assert again.symbols is None               # 예외가 아니라 None
    assert again.files                          # 나머지는 정상


def test_grep_argv_excludes_symbol_index_glob(snap, monkeypatch):
    """`.symbols` 도 우리가 스냅샷 루트에 얹은 파일이다 — 빼지 않으면 내용
    검색이 매번 색인 자신을 때린다(`.files` 마커 배제와 같은 이유)."""
    argv = []
    real = codecache.subprocess.Popen

    def spy(args, *a, **k):
        argv.extend(args)
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    codecache.grep(snap, "src/")
    marker = "!/" + symbols.SYMBOLS_NAME
    assert marker in argv
    assert argv[argv.index(marker) - 1] == "-g"


def test_grep_is_deterministic_at_the_cap(repo):
    """상한에서 잘라도 같은 질의는 같은 300줄을 낸다."""
    path, (s1, s2) = repo
    # 히트가 상한을 넘도록 파일을 여럿 만든다
    files = {f"m/f{i}.java": "class Z {}\n// needle\n// needle\n// needle\n// needle\n"
             for i in range(40)}
    s3 = _commit(path, "many", **files)
    snap = codecache.snapshot("edge", s3)
    a = codecache.grep(snap, "needle", max_lines=20)
    b = codecache.grep(snap, "needle", max_lines=20)
    assert a.truncated and b.truncated
    assert a.hits == b.hits            # 완전히 같아야 한다(spans 까지)


def test_grep_hits_lines_ascending_within_file_and_file_order_stable(repo):
    """rg `--sort path` 는 디렉터리 단위 정렬이라 전역 사전순과 다를 수 있다
    (`a/`(디렉터리)가 `a-c`(파일) 앞, 파이썬은 `a-c` < `a/b`). 계약은 셋이다:
    파일 안 줄 오름차순 · 파일이 두 토막으로 안 갈라짐 · 두 실행의 파일 순서 동일."""
    path, (s1, s2) = repo
    s3 = _commit(path, "two", **{"b/late.java": "// needle\n",
                                 "a/early.java": "// needle\n// needle\n"})
    snap = codecache.snapshot("edge", s3)
    a = codecache.grep(snap, "needle")
    b = codecache.grep(snap, "needle")
    order_a = []
    for p, n, _t, _sp in a.hits:
        if not order_a or order_a[-1] != p:
            assert p not in order_a, "파일이 두 토막으로 갈라졌다"
            order_a.append(p)
    order_b = [p for i, (p, *_r) in enumerate(b.hits) if i == 0 or b.hits[i - 1][0] != p]
    assert order_a == order_b
    by = {}
    for p, n, _t, _sp in a.hits:
        by.setdefault(p, []).append(n)
    assert all(ns == sorted(ns) for ns in by.values())


def test_spans_are_character_offsets_not_bytes(repo):
    """한글이 앞에 있는 줄에서 매치 자리가 어긋나면 안 된다(실측 함정)."""
    path, (s1, s2) = repo
    s3 = _commit(path, "kr", **{"k/K.java": "// 수신자 해석 emitter 를 본다\n"})
    snap = codecache.snapshot("edge", s3)
    res = codecache.grep(snap, "emitter")
    p, n, text, spans = res.hits[0]
    assert spans, "매치 자리가 비었다"
    cs, ce = spans[0]
    assert text[cs:ce] == "emitter"


# ── Task 9: 좁힘 glob(`-g`) ─────────────────────────────────────────────────

def test_grep_accepts_globs(repo):
    path, (s1, s2) = repo
    s3 = _commit(path, "mix", **{"a/x.java": "// needle\n", "b/y.md": "needle\n"})
    snap = codecache.snapshot("edge", s3)
    res = codecache.grep(snap, "needle", globs=["*.java"])
    assert [p for p, _n, _t, _sp in res.hits] == ["a/x.java"]


def test_grep_rejects_glob_that_is_an_option(repo):
    """`-g` 값이 옵션처럼 생겨도 rg 옵션이 되면 안 된다."""
    path, (s1, s2) = repo
    snap = codecache.snapshot("edge", s2)
    res = codecache.grep(snap, "class", globs=["--files"])
    # 실측(rg 14.1.1): `-g --files` 는 값으로 받혀 어떤 경로에도 안 맞는 glob 이 된다
    # — rc 1, 히트 0, 오류 없음. `--files` 옵션이 됐다면 JSON 이 아닌 경로 목록이
    # stdout 에 나와 파서가 전부 버리고 rc 0 이었을 것이다.
    assert res.error is None and res.hits == []


def test_grep_glob_star_does_not_reinclude_index_files(repo):
    """rg 의 `-g` 는 여러 glob 이 한 경로에 맞으면 **뒤에 준 것이 이긴다**.
    사용자 glob(`*`)이 우리 배제(`!/.files`·`!/.symbols`) 뒤에 오면 색인
    자신이 다시 검색 대상이 되어 심볼 줄 전부가 히트로 뜬다 — 배제는 사용자
    glob 뒤에 있어야 한다(리뷰 수리 1)."""
    path, (s1, s2) = repo
    snap = codecache.snapshot("edge", s2)
    # 색인 두 파일만 담고 있는 문자열을 질의로 쓴다 — `.files` 는 경로 목록,
    # `.symbols` 는 `이름␟종류␟경로␟행` 이라 둘 다 `src/A.java` 를 품고, 실제
    # 파일 본문엔 그 문자열이 없다(`class A { … }`).
    assert os.path.exists(os.path.join(snap.root, symbols.SYMBOLS_NAME))
    assert "src/A.java" in open(os.path.join(snap.root, symbols.SYMBOLS_NAME), encoding="utf-8").read()
    for user in (["*"], [".*"], ["*s"], ["*", "*.java"]):
        res = codecache.grep(snap, "src/A.java", globs=user)
        assert [p for p, _n, _t, _sp in res.hits] == [], (user, res.hits)
    # 사용자 glob `*` 이 진짜 파일까지 막지는 않는다 — 배제 위치만 바뀐 것
    res = codecache.grep(snap, "class", globs=["*"])
    assert [p for p, _n, _t, _sp in res.hits] == ["src/A.java"]


def test_grep_globs_argv_cap_and_blank_skip(snap, monkeypatch):
    """화면에서 오는 값이다 — 빈 조각은 버리고 8개까지만 `-g` 로 넘긴다.
    우리 배제 glob 두 개(`.files`·`.symbols`)는 **사용자 glob 뒤에** 남아야
    한다(rg 는 뒤의 glob 이 이긴다)."""
    argv = []
    real = codecache.subprocess.Popen

    def spy(args, *a, **k):
        argv.extend(args)
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    def passed():
        got = [argv[i + 1] for i, a in enumerate(argv) if a == "-g"]
        assert got[-2:] == ["!/.files", "!/" + symbols.SYMBOLS_NAME]
        return got[:-2]
    codecache.grep(snap, "class", globs=[f"*.g{i}" for i in range(10)])
    assert passed() == [f"*.g{i}" for i in range(codecache.GLOBS_MAX)]
    argv.clear()
    codecache.grep(snap, "class", globs=["", " *.java ", "  ", None])
    assert passed() == ["*.java"]


# ── Task 14 위생: rc 2 의 진짜 원인·사라진 스냅샷·PEP 604·비-UTF-8 ──────────

def test_grep_rc2_in_fixed_mode_is_not_called_a_regex_error(snap, tmp_path, monkeypatch):
    """위생 1 — `-F` 모드에선 정규식 오류가 불가능하다. rc 2 는 I/O·순회 실패
    (rg 14.1.1 실측: 권한 없는 파일 하나면 히트를 찍고도 2)인데 '정규식 오류' 로
    내면 원인을 거짓말한다. 찍힌 히트는 `GrepResult.hits` 에 남긴다(데이터 계약 —
    /search 본문 탭 `_text_hits` 가 읽는다. /code 조각은 alert 만 낸다, R23)."""
    hit = ('{"type":"match","data":{"path":{"text":"./A.java"},"lines":{"text":"class A {}\\n"},'
           '"line_number":1,"submatches":[{"start":0,"end":5}]}}')
    monkeypatch.setattr(codecache, "RG", _fake_rg(
        tmp_path, f"printf '%s\\n' '{hit}'\n"          # dash 의 echo 는 \n 을 풀어 JSON 을 깨니 printf
                  "echo 'rg: ./B.java: Permission denied (os error 13)' >&2\nexit 2\n"))
    res = codecache.grep(snap, "class")
    assert res.error and "정규식" not in res.error and "Permission denied" in res.error
    assert res.hits == [("A.java", 1, "class A {}", ((0, 5),))]


def test_grep_bad_glob_is_called_a_glob_error(snap):
    """위생 32 — 잘못된 glob 도 rc 2 다(실측 stderr `rg: error parsing glob '['`)."""
    res = codecache.grep(snap, "class", globs=["["])
    assert res.error and res.error.startswith("glob 오류") and res.hits == []


def test_grep_vanished_snapshot_root_is_confessed(snap):
    """위생 2 — evict 가 루트를 지운 뒤의 grep. `Popen(cwd=없는 디렉터리)` 도
    `FileNotFoundError` 라 'rg 가 없다' 로 뭉개졌다."""
    shutil.rmtree(snap.root)
    res = codecache.grep(snap, "class")
    assert res.error and "스냅샷" in res.error and "rg 가 없다" not in res.error


def test_no_pep604_union_annotation_in_codecache():
    """위생 8 — `str | None` 은 3.10+ 전용. 옛 배포판으로 옮기면 import 가 죽는다."""
    src = open(os.path.join(os.path.dirname(codecache.__file__), "codecache.py"), encoding="utf-8").read()
    assert " | None" not in src


def test_grep_skips_non_utf8_lines_without_error(repo):
    """위생 27 — 유효하지 않은 UTF-8 줄은 rg 가 `lines.bytes` 로 주고 우리는
    건너뛴다(오류가 아니다). 계약을 테스트로 박아 둔다."""
    path, (s1, s2) = repo
    s3 = _commit(path, "bad", **{"src/bad.txt": b"needle \xff\xfe\n", "src/ok.txt": "needle ok\n"})
    snap = codecache.snapshot("edge", s3)
    res = codecache.grep(snap, "needle")
    assert res.error is None
    assert res.hits == [("src/ok.txt", 1, "needle ok", ((0, 6),))]


# ── Task 1: grep 손잡이 확장(대소문자 3태·단어 단위·파일 목록·건너뛰기) ─────

def _argv_of(snap, monkeypatch, **kw):
    """grep 이 만드는 rg argv 를 잡아낸다 — 기존 spy 패턴과 같은 방식으로
    진짜 Popen 에 위임한다(가짜로 바꾸면 `finally` 의 `stdout.close()` 가 터진다:
    `iter(())` 엔 `close` 가 없다). 스냅샷이 작아 rg 실행은 실측 ~40ms 라 싸다.
    `files=` 가 없는 경로를 가리키면 rg 는 rc 2 로 끝나지만 여기선 argv 만 잰다."""
    argv = []
    real = codecache.subprocess.Popen

    def spy(args, *a, **k):
        argv.extend(args)
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    codecache.grep(snap, "q", **kw)
    return argv


def test_case_auto_is_smart_case(snap, monkeypatch):
    """기본은 smart-case(`-S`) — 옛 동작 그대로다."""
    a = _argv_of(snap, monkeypatch)
    assert "-S" in a and "-s" not in a and "-i" not in a


def test_case_sensitive_replaces_smart_case(snap, monkeypatch):
    a = _argv_of(snap, monkeypatch, case="s")
    assert "-s" in a and "-S" not in a


def test_case_insensitive_replaces_smart_case(snap, monkeypatch):
    a = _argv_of(snap, monkeypatch, case="i")
    assert "-i" in a and "-S" not in a


def test_word_adds_w(snap, monkeypatch):
    assert "-w" in _argv_of(snap, monkeypatch, word=True)
    assert "-w" not in _argv_of(snap, monkeypatch)


def test_files_replace_dot_target(snap, monkeypatch):
    """`files` 는 `.` 을 **대체한다** — 더하는 게 아니다. 아니면 목록을 줘도
    트리 전체를 훑어 '이 파일들만' 이라는 계약이 무너진다."""
    a = _argv_of(snap, monkeypatch, files=["a/b.java", "c.py"])
    assert a[-3:] == ["--", "a/b.java", "c.py"]
    assert a.count(".") == 0


def test_our_excludes_stay_after_user_globs(snap, monkeypatch):
    """rg 는 뒤 glob 이 이긴다 — 사용자 `*` 가 우리 배제를 뒤집으면 안 된다.
    손잡이(`word`·`case`)를 얹어도 순서는 그대로여야 한다."""
    a = _argv_of(snap, monkeypatch, globs=["*"], word=True, case="i")
    assert a.index("!/.files") > a.index("*")
    assert a.index("!/" + symbols.SYMBOLS_NAME) > a.index("*")


def test_unknown_case_falls_back_to_auto(snap, monkeypatch):
    """화면에서 오는 값이라 모르는 값이 올 수 있다 — 터지지 말고 기본으로."""
    a = _argv_of(snap, monkeypatch, case="zzz")
    assert "-S" in a


def test_skip_drops_leading_hits_only(snap):
    """`skip` 은 '더 보기' 페이징용이다 — 같은 질의의 앞 N 개만 버리고 나머지는
    안 건드린 실행의 꼬리와 (spans 까지) 글자 하나 안 틀리고 같아야 한다.
    `src/C.txt` 는 `HIT line i` 400줄이라 per_file 을 풀면 히트가 넉넉하다."""
    plain = codecache.grep(snap, "HIT", per_file=1000, max_lines=10)
    paged = codecache.grep(snap, "HIT", per_file=1000, max_lines=10, skip=2)
    assert len(plain.hits) == 10
    assert paged.hits == plain.hits[2:]
    assert len(paged.hits) == 8


def test_skip_does_not_change_the_truncation_verdict(snap):
    """잘림 판정은 *질의만의* 함수다 — `max_lines` 를 skip 을 포함한 총량으로
    읽기 때문에 페이지가 뒤로 가도 판정이 안 흔들린다. 안 잘리는 질의에서도
    같다(잘림 아님이 skip 때문에 잘림으로 뒤집히지 않는다)."""
    a = codecache.grep(snap, "HIT", per_file=1000, max_lines=10)
    b = codecache.grep(snap, "HIT", per_file=1000, max_lines=10, skip=5)
    assert a.truncated is True and b.truncated is True
    c = codecache.grep(snap, "hello", max_lines=10)
    d = codecache.grep(snap, "hello", max_lines=10, skip=1)
    assert c.truncated is False and d.truncated is False
    assert c.hits and d.hits == c.hits[1:] == []


# ── Task 2: 총계(`count`) — 잘렸을 때만 부르는 곁다리 ────────────────────────

def _count_argv(snap, monkeypatch, q="hit", **kw):
    """`count` 가 만드는 rg argv 를 잡아낸다 — grep 쪽 `_argv_of` 와 같은 방식으로
    **진짜 `subprocess.run` 에 위임한다**. 가짜로 갈아치우면 반환값을 우리가
    지어내야 하고, 그러면 재는 게 argv 가 아니라 우리 가짜가 된다.
    스냅샷이 작아 rg 실행은 싸다(실측 ~10ms)."""
    argv = []
    real = codecache.subprocess.run

    def spy(args, *a, **k):
        argv.extend(args)
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "run", spy)
    codecache.count(snap, q, **kw)
    return argv


def test_count_returns_lines_and_files(snap):
    """`rg --count` 의 파일별 값을 합산한다. `"hit"` 는 전부 소문자라 smart-case
    가 무시 모드로 떨어져 `src/B.java`(`hit i` 10줄)와 `src/C.txt`(`HIT line i`
    400줄) 둘 다 때린다."""
    got = codecache.count(snap, "hit")
    assert got is not None
    lines, files = got
    assert lines > 0 and files > 0
    assert lines >= files          # 파일당 최소 1줄


def test_count_respects_per_file_cap(snap):
    """표시 줄 수와 **같은 단위**로 세야 한다 — `-m` 을 빼면 총계가 다른 것을
    센다. 실측(이 픽스처): per_file=1 이면 (2, 2), per_file=3 이면 (6, 2) —
    상한을 빼면 둘 다 (410, 2) 로 같아져 이 그물이 무너진다."""
    a = codecache.count(snap, "hit", per_file=1)
    b = codecache.count(snap, "hit", per_file=3)
    assert a == (2, 2) and b == (6, 2)
    assert a[0] < b[0]
    assert a[1] == b[1]            # 파일 수는 상한과 무관하다


def test_count_none_when_rg_missing(snap, monkeypatch):
    """rg 가 없으면 None — 총계가 없다고 검색이 실패하면 안 된다(fail-soft)."""
    monkeypatch.setattr(codecache, "RG", "/nonexistent/rg")
    assert codecache.count(snap, "x") is None


def test_count_honours_globs(snap):
    """좁힘 칸이 총계에도 먹어야 한다 — 표시는 좁고 총계만 넓으면 두 수가
    다른 것을 센다. `*.txt` 는 `src/C.txt` 하나로 좁힌다."""
    narrow = codecache.count(snap, "hit", globs=["*.txt"])
    wide = codecache.count(snap, "hit")
    assert narrow is not None and wide is not None
    assert narrow[1] < wide[1]


def test_count_word_narrows_and_no_match_is_zero_not_none(snap):
    """`-w` 는 단어 경계로 감싼다 — 고정 문자열 `hi` 가 `hit`·`HIDDEN` 안을
    때리던 게 사라진다. 그리고 **매치 0 은 실패가 아니다**: rg 는 매치가 없으면
    rc 1 로 끝나는데 그건 성공이라 `(0, 0)` 이어야 한다(None 이면 화면이 총계를
    '못 셌다' 로 접어 잘림 안내가 사라진다)."""
    wide = codecache.count(snap, "hi")
    assert wide is not None and wide[0] > 0
    assert codecache.count(snap, "hi", word=True) == (0, 0)


def test_count_our_excludes_stay_after_user_globs(snap, monkeypatch):
    """`grep` 과 같은 규율 — 우리 배제는 **맨 뒤**다. rg 는 뒤 glob 이 이기므로
    앞에 두면 사용자 `*` 한 글자가 배제를 뒤집어 색인 자신(`.files`·`.symbols`)이
    총계에 섞인다. `count` 는 argv 를 자기가 따로 조립하니 제 그물이 필요하다."""
    a = _count_argv(snap, monkeypatch, globs=["*"])
    assert a.index("!/.files") > a.index("*")
    assert a.index("!/" + symbols.SYMBOLS_NAME) > a.index("*")


def test_count_path_with_colon_is_not_dropped(snap):
    """`--count` 출력은 `<경로>:<수>` 라 경로 안의 `:`(`src/weird:name.txt`)가
    파서를 흔든다 — `rpartition(":")` 로 **마지막** `:` 뒤만 수로 읽는다."""
    assert codecache.count(snap, "hello") == (1, 1)


def test_count_per_file_cap_reaches_argv(snap, monkeypatch):
    """상한이 argv 까지 실제로 간다 — 기본은 `HITS_PER_FILE`, 주면 그 값."""
    a = _count_argv(snap, monkeypatch, per_file=7)
    assert a[a.index("-m") + 1] == "7"
    b = _count_argv(snap, monkeypatch)
    assert b[b.index("-m") + 1] == str(codecache.HITS_PER_FILE)


def test_count_blank_query_is_none_not_zero(snap):
    """빈 질의는 rg 를 안 돌린다 — 계약은 `(0, 0)` 이 아니라 None 이다.
    `(0, 0)` 은 '세어 봤더니 0' 이고 None 은 '안 셌다' 라 화면이 다르게 접는다."""
    assert codecache.count(snap, "") is None
    assert codecache.count(snap, "   ") is None
    assert codecache.count(snap, "x" * (codecache.Q_MAX + 1)) is None


# ── read_lines — 히트 펼치기용 구간 읽기(이슈 #380 Task 4) ────────────────

def test_read_lines_returns_inclusive_range(snap):
    """1-기반·양끝 포함이다 — `#L<n>` 앵커와 같은 셈을 써야 맥락이 히트에 맞는다."""
    with open(os.path.join(snap.root, "a.txt"), "w") as f:
        f.write("\n".join(f"line{i}" for i in range(1, 21)))
    assert codecache.read_lines(snap, "a.txt", 5, 7) == ["line5", "line6", "line7"]


def test_read_lines_clamps_at_file_edges(snap):
    """파일 밖으로 나간 구간은 있는 데까지만 — 예외도 빈 줄 채움도 아니다."""
    with open(os.path.join(snap.root, "b.txt"), "w") as f:
        f.write("one\ntwo\n")
    assert codecache.read_lines(snap, "b.txt", -3, 99) == ["one", "two"]
    assert codecache.read_lines(snap, "b.txt", 9, 12) == []          # 끝 너머는 빈 목록
    assert codecache.read_lines(snap, "b.txt", 5, 2) is None         # 뒤집힌 구간은 None
    assert codecache.read_lines(snap, "nope.txt", 1, 2) is None      # 없는 파일도 None


def test_read_lines_reads_past_the_viewer_byte_cap(snap):
    """**뷰어가 자르는 크기의 파일에서도 그 너머 줄을 낸다.**

    계약은 '줄 단위로 흘려 읽는다' 인데 출력만 보면 전체를 올려 자른 구현과
    구별이 안 된다 — 그래서 `codeview.CODE_VIEW_MAX_BYTES`(2MB) 를 넘기고 그
    상한 **뒤쪽** 줄을 요구한다. `read_blob(limit=상한)` 으로 통째 읽는 구현은
    여기서 빈 목록을 내며 죽는다."""
    import codeview                       # 상한 상수만 본다(모듈 수준 의존은 안 만든다)
    p = os.path.join(snap.root, "big.txt")
    with open(p, "w") as f:
        for i in range(1, 200001):
            f.write(f"row{i:07d}\n")      # 11바이트/줄 → 약 2.2MB
    assert os.path.getsize(p) > codeview.CODE_VIEW_MAX_BYTES
    assert codecache.read_lines(snap, "big.txt", 199998, 200000) == \
        ["row0199998", "row0199999", "row0200000"]


def test_read_lines_refuses_paths_outside_the_snapshot(snap):
    """루트 밖은 None. 라우트에서는 `check_file` 이 1차 관문이지만 그 검증을
    안 거치는 다음 호출자가 생기면 그대로 doc root 밖이 열린다 — 여기서도 막는다.
    **표적은 실존해야 그물이 산다**(없는 파일은 방어가 없어도 None 이다)."""
    outside = os.path.join(os.path.dirname(os.path.dirname(snap.root)), "outside.txt")
    with open(outside, "w") as f:
        f.write("secret\n")
    assert os.path.isfile(outside)
    assert codecache.read_lines(snap, "../../outside.txt", 1, 2) is None
    assert codecache.read_lines(snap, outside, 1, 2) is None          # 절대 경로도


def test_read_lines_survives_garbage_paths(snap):
    """NUL 같은 쓰레기 경로에 예외를 던지지 않는다 — 던지면 `handle` 의 포괄
    except 가 조각 대신 페이지를 접는다."""
    assert codecache.read_lines(snap, "a\0b.txt", 1, 2) is None
    assert codecache.read_lines(snap, "", 1, 2) is None


# ── 순위 본문 검색 `grep_ranked`·경로 등급 `code_tier`(이슈 #1435) ─────────────────
#
# 통합검색 코드 본문은 「맞는 파일을 전부 모은 뒤 경로 등급으로 세워 앞 limit 개」 다(설계 D1). 경로 사전순으로
# 줄 상한에서 rg 를 죽이면 `.github`·`docs`·`evidence` 가 소스보다 먼저 칸을 채웠다(착수 전 실측).

@pytest.mark.parametrize("path,tier", [
    ("evidence/2026-11-12-x/run.sh", 4),
    ("docs/superpowers/evidence/a/b.txt", 4),
    ("webapp-manager/src/main/webapp/_wpack_/ui/a.js", 4),
    ("docs/superpowers/x.md", 4),                       # 규칙 순서 — 문서보다 기록이 먼저
    ("lib/vendor.min.js", 4),
    ("docs/dev/guide.html", 3),
    ("docs-src/guides/a.html", 3),
    ("mod/src/main/x.md", 3),                           # 규칙 순서 — 본 소스보다 문서가 먼저
    ("README.md", 3),
    ("webapp-manager/src/main/java/A.java", 0),
    ("webapp-manager/src/test/java/AT.java", 1),
    ("tests/e2e/a.spec.ts", 1),
    ("tools/watchdog/test/x.py", 1),
    ("e2e/phase3-scripts/env.sh", 1),
    ("build.gradle", 2),
    ("tools/watchdog/search.py", 2),
    ("src/mainline/A.java", 2),                         # 조각 단위 — `main` 의 접두가 아니다
])
def test_code_tier_table(path, tier):
    assert codecache.code_tier(path) == tier


def _tree(root, files):
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return str(root)


_RANKED = ["docs/a.md", "evidence/e.txt", "m/src/main/A.java", "m/src/test/AT.java", "b.js", "m/_wpack_/w.js"]


def test_grep_ranked_orders_by_tier_then_path(tmp_path):
    root = _tree(tmp_path, {p: "x rankneedle y\n" for p in _RANKED})
    r = codecache.grep_ranked(root, "rankneedle", limit=50)
    assert r.error is None and r.truncated is False and r.cancelled is False
    assert [h[0] for h in r.hits] == ["m/src/main/A.java", "m/src/test/AT.java", "b.js", "docs/a.md",
                                      "evidence/e.txt", "m/_wpack_/w.js"]
    assert r.hits[0][1:] == (1, "x rankneedle y", ((2, 12),))     # 단계 2 가 줄·스팬을 채운다


def test_grep_ranked_limit_and_truncated(tmp_path):
    root = _tree(tmp_path, {p: "rankneedle\n" for p in _RANKED})
    r = codecache.grep_ranked(root, "rankneedle", limit=2)
    assert [h[0] for h in r.hits] == ["m/src/main/A.java", "m/src/test/AT.java"]
    assert r.truncated is True
    exact = codecache.grep_ranked(root, "rankneedle", limit=len(_RANKED))
    assert len(exact.hits) == len(_RANKED) and exact.truncated is False


def test_grep_ranked_is_deterministic(tmp_path):
    """병렬 rg 는 출력 순서가 매번 다르다 — 모은 뒤 세우므로 결과는 질의와 트리만의 함수다."""
    dirs = ["m/src/main", "m/src/test", "docs", "evidence/x", "tools", "m/_wpack_"]
    root = _tree(tmp_path, {f"{dirs[i % len(dirs)]}/f{i:03d}.txt": f"line\nrankneedle {i}\n" for i in range(300)})
    runs = [codecache.grep_ranked(root, "rankneedle", limit=50) for _ in range(5)]
    assert all(r.hits == runs[0].hits for r in runs)
    assert len(runs[0].hits) == 50 and runs[0].truncated is True
    assert {codecache.code_tier(h[0]) for h in runs[0].hits} == {0}       # 본 소스 50개가 먼저 찬다


def test_grep_ranked_extra_files_reach_ignored_files_once(tmp_path):
    root = _tree(tmp_path, {".gitignore": "Hidden.java\n", "Hidden.java": "rankneedle\n",
                            "Plain.java": "rankneedle\n"})
    _g(tmp_path, "init", "-q")                 # rg 는 git 저장소 안에서만 `.gitignore` 를 읽는다
    plain = codecache.grep_ranked(root, "rankneedle", limit=10, exclude=("!/.git",))
    assert [h[0] for h in plain.hits] == ["Plain.java"]
    more = codecache.grep_ranked(root, "rankneedle", limit=10, exclude=("!/.git",),
                                 extra_files=["Hidden.java", "Plain.java"])
    assert [h[0] for h in more.hits] == ["Hidden.java", "Plain.java"]      # 겹친 Plain.java 는 한 번


def test_grep_ranked_knobs_reach_both_stages(tmp_path):
    """손잡이는 단계 1(어느 파일)과 단계 2(어느 줄) 둘 다에 실린다 — 단계 2 에 안 실리면 첫 줄이 다른 줄이 된다."""
    root = _tree(tmp_path, {"case.txt": "Rankneedle\nrankneedle\n", "word.txt": "rankneedles\nrankneedle\n",
                            "re.txt": "ra+nk\nraaank\n", "A.java": "rankneedle\n", "b.txt": "rankneedle\n"})
    lines = lambda r: {h[0]: h[1] for h in r.hits}                         # noqa: E731
    assert lines(codecache.grep_ranked(root, "rankneedle", limit=10, case="s"))["case.txt"] == 2
    assert lines(codecache.grep_ranked(root, "rankneedle", limit=10))["case.txt"] == 1
    assert "word.txt" not in lines(codecache.grep_ranked(root, "Rankneedle", limit=10, case="s"))
    assert lines(codecache.grep_ranked(root, "rankneedle", limit=10, word=True))["word.txt"] == 2
    assert lines(codecache.grep_ranked(root, "ra+nk", limit=10, regex=True))["re.txt"] == 2
    assert lines(codecache.grep_ranked(root, "ra+nk", limit=10))["re.txt"] == 1
    only = codecache.grep_ranked(root, "rankneedle", limit=10, globs=["*.java"])
    assert [h[0] for h in only.hits] == ["A.java"]
    bad = codecache.grep_ranked(root, "(", limit=10, regex=True)
    assert bad.hits == [] and bad.error.startswith("정규식 오류:")


def test_grep_ranked_first_stage_argv_is_parallel_list(tmp_path, monkeypatch):
    """단계 1 은 `--sort` 없는 `-l --null` 이다(정렬은 rg 를 단일 스레드로 떨군다). 늘 빼는 자리는 사용자 glob 뒤."""
    root = _tree(tmp_path, {"a.txt": "rankneedle\n"})
    calls = []
    real = codecache.subprocess.Popen

    def spy(args, *a, **k):
        calls.append(list(args))
        return real(args, *a, **k)
    monkeypatch.setattr(codecache.subprocess, "Popen", spy)
    codecache.grep_ranked(root, "rankneedle", limit=5, globs=["*"], exclude=("!/.git",), extra_files=["a.txt"])
    first = calls[0]
    assert "-l" in first and "--null" in first and "--sort" not in first and "--hidden" in first
    assert first.index("*") < first.index("!/.git")
    assert first[-3:] == ["--", ".", "a.txt"]
    assert "--json" in calls[1] and calls[1][-1] == "a.txt"                  # 단계 2 는 고른 파일만


def test_grep_ranked_cancel_before_first_stage(tmp_path):
    import threading
    root = _tree(tmp_path, {"a.txt": "rankneedle\n"})
    ev = threading.Event()
    ev.set()
    r = codecache.grep_ranked(root, "rankneedle", limit=5, cancel=ev)
    assert r.cancelled is True and r.hits == []


def test_grep_ranked_partial_first_stage_still_fills_lines(tmp_path, monkeypatch):
    """단계 1 이 반쪽 목록을 낸 뒤 표식이 서도(`partial=True`) 그 반쪽은 단계 2 를 돈다(설계 D2) — 표식을 단계 2
    에 넘기면 `_rg_stream` 이 곧바로 빈 결과를 낸다."""
    import threading
    root = _tree(tmp_path, {"m/src/main/A.java": "rankneedle\n", "b.txt": "rankneedle\n"})
    ev = threading.Event()

    def half(*a, **kw):
        ev.set()
        return codecache.GrepResult(["b.txt"], False, ms=3, cancelled=True)
    monkeypatch.setattr(codecache, "_rg_paths", half)
    r = codecache.grep_ranked(root, "rankneedle", limit=5, cancel=ev, partial=True)
    assert r.cancelled is True and [h[:3] for h in r.hits] == [("b.txt", 1, "rankneedle")]
    whole = codecache.grep_ranked(root, "rankneedle", limit=5, cancel=ev, partial=False)
    assert whole.cancelled is True and whole.hits == []


def test_grep_ranked_blank_and_long_query(tmp_path):
    root = _tree(tmp_path, {"a.txt": "x\n"})
    assert codecache.grep_ranked(root, "  ", limit=5).hits == []
    long_q = codecache.grep_ranked(root, "x" * (codecache.Q_MAX + 1), limit=5)
    assert long_q.hits == [] and "너무 길다" in long_q.error


def test_half_deleted_snapshot_does_not_block_the_next_build(repo):
    """지우다 꺼져 `.files` 없이 남은 폴더가 있어도 그 커밋은 다시 풀린다. 이름을 바꿔 둔 나머지는 다음 `evict` 가 지운다."""
    path, shas = repo
    root = codecache.sha_dir("edge", shas[-1])
    codecache.snapshot("edge", shas[-1])
    os.unlink(os.path.join(root, codecache.FILES_NAME))
    os.makedirs(root + ".1" + codecache.DEL)
    assert codecache.load("edge", shas[-1]) is None
    assert codecache.snapshot("edge", shas[-1]).files
    codecache.evict()
    assert not [n for n in os.listdir(os.path.dirname(root)) if n.endswith(codecache.DEL)]
