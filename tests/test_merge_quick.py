"""머지 큐 — 짧은 점검으로 머지하고 빨강은 기준 브랜치와 견준다(`[gate.quick]`, 이슈 #20121).

그물의 축: ① 요청마다 짧은 점검이 돌고(브랜치가 base 를 담았어도), 선언한 경로나 스키마를 고친 요청은 전체 시험을 먼저 받는다
② 빨강이면 진 시험만 머지 커밋과 base 에서 다시 돈다(이슈 #20837) — 이 요청 탓이 하나라도 있으면 실패, 흔들림과 base 탓뿐이면 머지, 못
가렸으면 한 번만 다시 줄을 세운다 ③ 이 저장소의 빨강은 큐를 세우지 않는다 ④ 올리는 것은 게이트가 잰 커밋뿐이다 — 그사이 브랜치나
base 가 움직이면 보류한다 ⑤ 같은 이슈가 제 탓으로 세 번, 까닭을 가리지 않고 여섯 번 이어 지면 사람을 부른다 ⑥ `quick` 이 없는 저장소의 글과 셈은 그대로다.

게이트 명령은 저장소 안의 가짜 스크립트(`gate.py`)다. `t/` 의 파일 하나가 시험 하나이고 첫 줄이 `레인=이름`, 둘째 줄이 그 트리에서의
결과다: `red` 늘 진다, `green` 늘 통과, `once` 첫 게이트와 다시 돌기에서만 진다, `first` 첫 게이트에서만 진다,
`shaky` 게이트에서만 진다, `later` 게이트와 첫 다시 돌기에서 진다, `blind` 늘 지고 다시 돌기가 못 잰다.
진짜 `bin/claude-test` 의 줄 꼴은 `test_claude_test_gate.py` 가, 그 줄을 읽는 법은 `test_gatefail.py` 가 지킨다.
"""
import json
import os
import sqlite3
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import defaults  # noqa: E402
import gatefail  # noqa: E402
import helpers  # noqa: E402
import merge_band  # noqa: E402
import merge_lane  # noqa: E402
import merge_progress  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402
from test_merge_worker import _sh, conn, repo  # noqa: E402,F401 — fixture·헬퍼 재사용


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    """요청은 이 머신에서 차례를 받았다 — 줄에 서는 몫은 `test_merge_worker_line.py` 가 잰다."""
    helpers.take_seat(monkeypatch)

GATE = '''import os, sys
args = sys.argv[1:]
log = os.environ["FAKE_GATE_LOG"]
with open(log, "a") as f:
    f.write(" ".join(a.partition("=")[0] if "=" in a else a for a in args) + "\\n")
calls = open(log).read().splitlines()
again = "--rerun" in args
nth = len([ln for ln in calls if "--rerun" not in ln])
nagain = len(calls) - nth


def say(s):
    print("[claude-test] " + s)


tests = {}
for n in sorted(os.listdir("t")):
    head, state = open(os.path.join("t", n), encoding="utf-8").read().split("\\n")[:2]
    tests[head] = {"green": False, "once": nth == 1 or again, "first": nth == 1 and not again, "shaky": not again,
                   "later": not again or nagain == 1, "idle": not again or "안 돎"}.get(state, state)
if args[:1] == ["--rerun"]:
    if os.path.exists("norerun"):
        sys.exit("[claude-test] 못 잼 · 수집이 깨졌다")
    for a in args[1:]:
        if tests.get(a) != "blind":
            say(f"다시 · {a} · " + ("없음" if a not in tests else tests[a] if tests[a] == "안 돎" else "짐" if tests[a] else "통과"))
    if any(tests.get(a) == "blind" for a in args[1:]):
        print("[claude-test] 못 잼 · 시한 300초를 넘겼다", file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


def lane(name):
    if name == "짧은점검" and os.path.exists("late"):
        say(f"{name} : 실패 · pytest 타임아웃(30초) · 돌던 시험 1개: tests/test_h.py::test_h(29초째) · "
            "오래 걸린 시험: tests/test_s.py::test_s(12초) · 끝난 시험 4개")
        return False
    bad = [h.partition("=")[2] for h, red in tests.items() if red and h.startswith(name + "=")]
    if not bad:
        say(f"{name} : 실행됨 · 9 passed in 1.00s")
        if os.path.exists("flaky"):
            say(f"{name} flaky · tests/test_f.py::test_f · 처음 사유: x")
        return True
    say(f"{name} : 실패 · rc=1 · {len(bad)} failed, 9 passed in 1.00s")
    for b in bad:
        say(f"{name} 진 테스트 · FAILED {b} - AssertionErro...")
    if os.path.exists("many"):
        say(f"{name} 진 테스트 · … 외 3건")
    return False


if not os.path.exists("nopub"):
    say("pubgate : 실행됨 · 고객사 0 in 1.00s")
ok = lane("짧은점검")
if args != ["--only", "precheck"]:
    if not ok and args != ["--no-stop"]:
        say("멈춤 · 짧은 점검이 져서 나머지 시험은 돌지 않았다")
    else:
        ok = lane("pytest") and ok
if os.path.exists("cut"):
    say("판정 : RED(시한에 끊김)")
    sys.exit(124)
say("판정 : " + ("초록" if ok else "RED"))
sys.exit(0 if ok else 1)
'''
QUICK_MARKS = ("pubgate : 실행됨", "짧은점검 : 실행됨", "판정 : 초록")
FULL_MARKS = ("짧은점검 : 실행됨", "pytest : 실행됨", "pubgate : 실행됨", "판정 : 초록")
GREP = r'(CREATE|ALTER|DROP) +(TABLE|INDEX|TRIGGER|UNIQUE)|^ *\("[a-z_]+", *"(TEXT|INTEGER|REAL|BLOB)\b'
A = "짧은점검=tests/test_a.py::test_가[a - b]"
B = "짧은점검=tests/test_b.py::test_b"
P = "pytest=tests/test_p.py::test_p"
R = "--rerun 짧은점검"
TAIL = merge_worker.NO_HALT_TAIL


def _put(root, files):
    for path, text in files.items():
        p = root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        _sh(root, "add", path)


def _commit(repo, branch, files, msg="work"):                  # noqa: F811
    """`branch` 에 커밋 하나 — 메인 체크아웃은 develop 으로 되돌려 둔다."""
    _sh(repo, "checkout", branch)
    _put(repo, files)
    _sh(repo, "commit", "-m", msg)
    _sh(repo, "checkout", "develop")
    return _sh(repo, "rev-parse", branch)


@pytest.fixture
def quick(repo, monkeypatch, tmp_path):                        # noqa: F811
    """짧은 점검으로 머지하는 저장소 — develop 에 가짜 게이트와 초록 시험 하나, feature 는 그 develop 을 담는다."""
    _commit(repo, "develop", {"gate.py": GATE, "t/z": "짧은점검=tests/test_z.py::test_z\ngreen\n"}, "게이트")
    _sh(repo, "checkout", "feature")
    _sh(repo, "merge", "--no-edit", "develop")
    _sh(repo, "checkout", "develop")
    monkeypatch.setenv("FAKE_GATE_LOG", str(tmp_path / "gate-calls"))
    gate = [sys.executable, "gate.py"]
    spec = config.MERGE_REPOS["edge"]
    monkeypatch.delitem(spec, "remote")
    for k, v in {"gate": gate, "gate_all": [*gate, "--no-stop"], "gate_rerun": [*gate, "--rerun"],
                 "gate_marks": FULL_MARKS, "gate_timeout": 60,
                 "quick": {"cmd": [*gate, "--only", "precheck"], "marks": QUICK_MARKS, "timeout": 30,
                           "full_paths": ("core.py", "deep/**/x.cfg"), "full_grep": GREP}}.items():
        monkeypatch.setitem(spec, k, v)
    return repo


@pytest.fixture
def seen(monkeypatch):
    out = {"repair": [], "notes": [], "gated": [], "before": []}
    monkeypatch.setattr(merge_worker, "launch_repair", lambda row, verdict, detail: out["repair"].append(
        (row["id"], verdict, detail)))
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, **kw: out["notes"].append((title, msg)))
    real = merge_worker.run_gate

    def spy(*a, **kw):
        c = tracker.connect()
        out["before"].append(tracker.merge_progress_map(c, [a[3]])[a[3]])
        c.close()
        res = real(*a, **kw)
        out["gated"].append(res[2])
        return res
    monkeypatch.setattr(merge_worker, "run_gate", spy)
    return out


def _row(conn, branch="feature", iid=None):                    # noqa: F811
    iid = iid or tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    return iid, rid


def _calls():
    try:
        with open(os.environ["FAKE_GATE_LOG"], encoding="utf-8") as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []


def _logs(conn, iid, head):                                    # noqa: F811
    return [e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith(head)]


def _no_halt(conn):                                            # noqa: F811
    return (tracker.setting_get(conn, merge_worker.halt_key("edge"), "") == ""
            and tracker.setting_get(conn, merge_worker.halt_meta_key("edge"), "") == "")


def _again(conn, rid):                                         # noqa: F811
    """다시 줄을 세운 표시 — 아직 안 세웠으면 빈 사전."""
    return json.loads(tracker.merge_req(conn, rid)["again"] or "{}")


def _flaky(conn):                                              # noqa: F811
    return [tuple(r) for r in conn.execute("SELECT mr_id, lane, test FROM merge_flaky ORDER BY id")]


def _requeued(conn, rid, seen):                                # noqa: F811
    """한 판 돌리고, 알림도 수리 세션도 없이 줄로 돌아갔는지 본다 → 행의 글."""
    before = len(seen["notes"])
    ok, summary, verdict = merge_worker.process(rid)
    row = tracker.merge_req(conn, rid)
    assert (ok, verdict, row["state"]) == (False, "held", "approved"), summary
    assert row["detail"].startswith("대기: 다시 재기 1/1 — ") and len(seen["notes"]) == before and seen["repair"] == []
    return row["detail"]


def _clean(repo):                                              # noqa: F811
    return len(_sh(repo, "worktree", "list").splitlines()) == 1 and not (
        (repo / ".worktrees").exists() and os.listdir(repo / ".worktrees"))


# ── 어느 시험을 돌지 고르기 ─────────────────────────────────────────────

@pytest.mark.parametrize("files,hit", [
    ({"core.py": "x = 1\n"}, "core.py"),
    ({"deep/a/b/c/x.cfg": "1\n"}, "deep/a/b/c/x.cfg"),                      # `**` 는 여러 층이다
    ({"deep/x.cfg": "1\n"}, "deep/x.cfg"),
    ({"db.py": 'SQL = "CREATE TABLE a(b)"\n'}, "db.py"),
    ({"sub/db.py": 'COLS = [\n    ("hold_until", "TEXT"),\n]\n'}, "sub/db.py"),     # 칸을 더하는 줄에는 ALTER 가 없다
    ({"old.py": "x = 2\n"}, "old.py"),                                      # 지운 줄에 걸린다
    ({"sub/core.py": "x\n", "b.md": "CREATE TABLE a(b)\n", "tests/t.py": '"CREATE TABLE a(b)"\n',
      "plugins/p/tests/deep/t.py": '"DROP TABLE a"\n', "tests/core.py": "x\n"}, ""),
    ({"db.py": "# 표를 만든다\n"}, ""),
])
def test_full_first_reason(quick, files, hit):
    """선언한 경로(뿌리 기준 glob)나 스키마 줄을 고친 요청만 전체 시험을 먼저 받는다. 시험 폴더와 파이썬 아닌 파일의 같은 글은 아니다."""
    _commit(quick, "develop", {"old.py": 'x = "DROP TABLE a"\n'})
    _sh(quick, "branch", "-f", "feature", "develop")
    _commit(quick, "feature", files)
    why = merge_worker.full_first_reason(config.merge_repo("edge"), "develop", "feature")
    assert (hit in why and why != "") if hit else why == "", why


@pytest.mark.parametrize("old,text", [("core.py", "x = 1\n"), ("db.py", '"CREATE TABLE a(b)"\n')])
def test_moving_a_listed_file_away_gets_the_full_test(quick, old, text):
    _commit(quick, "develop", {old: text * 20})
    _sh(quick, "branch", "-f", "feature", "develop")
    _sh(quick, "checkout", "feature")
    _sh(quick, "mv", old, "moved.py")
    _sh(quick, "commit", "-m", "옮긴다")
    _sh(quick, "checkout", "develop")
    assert old in merge_worker.full_first_reason(config.merge_repo("edge"), "develop", "feature")


def test_full_first_reason_names_up_to_three_paths(quick):
    _commit(quick, "feature", {f"deep/{i}/x.cfg": "1\n" for i in range(5)})
    why = merge_worker.full_first_reason(config.merge_repo("edge"), "develop", "feature")
    assert [f"deep/{i}/x.cfg" in why for i in range(5)] == [True] * 3 + [False] * 2 and "외 2건" in why


def test_full_first_reason_looks_only_at_what_the_branch_changed(quick):
    _commit(quick, "develop", {"core.py": "x = 1\n", "db.py": '"CREATE TABLE a(b)"\n'})
    assert merge_worker.full_first_reason(config.merge_repo("edge"), "develop", "feature") == ""


@pytest.mark.parametrize("branch,grep", [("no-such-branch", GREP), ("feature", "(")])
def test_unmeasured_choice_gets_the_full_test(quick, monkeypatch, branch, grep):
    spec = config.merge_repo("edge")
    spec["quick"] = dict(spec["quick"], full_grep=grep)
    assert "못 쟀다" in merge_worker.full_first_reason(spec, "develop", branch)


# ── 초록 ──────────────────────────────────────────────────────────────

def test_green_quick_check_runs_even_when_branch_has_base(conn, quick, seen):       # noqa: F811
    assert merge_worker.base_is_merged(str(quick), "develop", "feature")
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    assert _calls() == ["--only precheck"]
    assert _sh(quick, "rev-parse", "develop") == seen["gated"][0]["merge"]
    done, = _logs(conn, iid, "[머지 완료]")
    assert "짧은 점검 초록" in done
    assert seen["repair"] == [] and _clean(quick)


def test_full_paths_request_gets_the_full_test_first(conn, quick, seen):            # noqa: F811
    _commit(quick, "feature", {"core.py": "x = 1\n"})
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    assert _calls() == [""], "인자 없는 전체 명령이 돈다"
    done, = _logs(conn, iid, "[머지 완료]")
    assert "전체 시험" in done and "core.py" in done


def test_full_test_waits_while_the_temp_place_is_short(conn, quick, seen, monkeypatch):      # noqa: F811
    """이슈 #20354 — 전체 시험 몫의 임시 자리가 없으면 돌지 않고 되돌린다. 빨강도 보류도 아니라 몇 번이 이어져도 실패로 내려가지 않고,
    알림은 한 번이다. 자리가 나면 그대로 돈다. 짧은 점검만 받는 요청은 재지 않는다."""
    short, gists = ["자리가 없다"], []
    monkeypatch.setattr(merge_worker.tmpsweep, "room_for_full", lambda: short[0])
    monkeypatch.setattr(merge_worker, "_notify", lambda row, title, msg, **kw: gists.append((title, kw["gist"])))
    _commit(quick, "feature", {"core.py": "x = 1\n"})
    iid, rid = _row(conn)
    tracker.merge_req_mark(conn, rid, "approved", "보류(2/3): 앞 사유")
    for _ in range(4):
        ok, _summary, verdict = merge_worker.process(rid)
        row = tracker.merge_req(conn, rid)
        assert (ok, verdict, row["state"]) == (False, "held", "approved"), row["detail"]
        assert row["detail"] == "대기: 자리 부족 — 자리가 없다 · 보류 2/3 유지"
    assert not os.path.exists(os.environ["FAKE_GATE_LOG"]), "게이트는 한 번도 안 돌았다"
    (title, gist), = gists
    assert title == "머지 대기" and "임시 폴더" in gist and "남이" not in gist
    assert seen["repair"] == [] and _no_halt(conn) and _clean(quick)
    short[0] = ""
    assert merge_worker.process(rid)[2] == "ok" and _calls() == [""]


def test_quick_check_does_not_measure_the_temp_place(conn, quick, seen, monkeypatch):      # noqa: F811
    monkeypatch.setattr(merge_worker.tmpsweep, "room_for_full", lambda: "자리가 없다")
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok" and _calls() == ["--only precheck"]


def test_flaky_passed_by_the_quick_check_is_recorded(conn, quick, seen):            # noqa: F811
    _commit(quick, "feature", {"flaky": "x\n"})
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    got = conn.execute("SELECT mr_id, repo, lane, test FROM merge_flaky").fetchall()
    assert [tuple(r) for r in got] == [(rid, "edge", "짧은점검", "tests/test_f.py::test_f")]


def test_quick_check_timeout_is_held_and_third_is_contention(conn, quick, seen, monkeypatch):      # noqa: F811
    def late(argv, cwd, env, timeout):
        assert timeout == 30, "짧은 점검의 시한은 제 칸이다"
        raise subprocess.TimeoutExpired(argv, timeout)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", late)
    _iid, rid = _row(conn)
    got = []
    for _ in range(3):
        got.append(merge_worker.process(rid)[2])
        assert tracker.merge_req(conn, rid)["state"] == ("approved" if got[-1] == "held" else "failed")
    assert got == ["held", "held", "contention"]
    assert "짧은 점검이 워커 시한에 끊겼다" in tracker.merge_req(conn, rid)["detail"]
    assert seen["repair"] == [] and _no_halt(conn)


def test_full_test_timeout_is_held_and_third_fails(conn, quick, seen, monkeypatch):    # noqa: F811
    """전체 시험의 시한은 전체 게이트 선언 그대로다(다시 돌기 몫이 얹히지 않는다). 시한 초과는 바쁜 날 느린 것이라 보류하고(이슈 #20631),
    세 번 이어지면 내린다. 보류 글에 초가 있으면
    남은 예산이 달라질 때마다 다시 알린다."""
    _commit(quick, "feature", {"core.py": "x = 1\n"})

    def late(argv, cwd, env, timeout):
        assert timeout == 60
        raise subprocess.TimeoutExpired(argv, timeout)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", late)
    _iid, rid = _row(conn)
    got = []
    for _ in range(3):
        got.append(merge_worker.process(rid)[2])
        row = tracker.merge_req(conn, rid)
        assert row["state"] == ("approved" if got[-1] == "held" else "failed")
        assert "전체 시험이 워커 시한에 끊겼다" in row["detail"] and "초" not in row["detail"]
    assert got == ["held", "held", "contention"]
    assert [title for title, _m in seen["notes"]] == ["머지 보류", "머지 경합"], "같은 까닭의 보류는 한 번만 알린다"
    assert seen["repair"] == [] and _no_halt(conn)


@pytest.mark.parametrize("files", [{}, {"core.py": "x = 1\n"}])
def test_gate_that_says_it_was_cut_is_held_and_not_compared(conn, quick, seen, files):       # noqa: F811
    """게이트가 124 로 끝났다(레인이 시한에만 끊겼다) — 짧은 점검이든 전체 시험이든 base 와 견주지 않고 보류한다."""
    _commit(quick, "develop", {"late": "x\n", "cut": "x\n"})
    if files:
        _commit(quick, "feature", files)
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "held"
    assert tracker.merge_req(conn, rid)["detail"].endswith(merge_worker.GATE_LATE_HOLD.removeprefix("보류: "))
    assert len(_calls()) == 1 and seen["repair"] == [] and _no_halt(conn)


# ── 빨강 — base 와 견준다 ──────────────────────────────────────────────

def test_red_that_base_also_fails_is_merged(conn, quick, seen):                     # noqa: F811
    _commit(quick, "develop", {"t/a": A + "\nred\n", "t/b": B + "\nred\n"})
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    assert _calls() == ["--only precheck", R + " 짧은점검", R + " 짧은점검"], "머지 커밋에서 한 번, base 에서 한 번"
    assert _sh(quick, "rev-parse", "develop") == seen["gated"][0]["merge"], "올라간 것은 게이트가 잰 커밋이다"
    done, = _logs(conn, iid, "[머지 완료]")
    assert "develop 에서도 진다" in done and A.partition("=")[2] in done and B.partition("=")[2] in done
    assert seen["repair"] == [] and _no_halt(conn) and _clean(quick)
    up = [s for s in tracker.merge_stages_map(conn, [rid])[rid] if s["name"] == "올리기"]
    assert [s["result"] for s in up] == ["done"], "머지된 요청의 올리기 칸이 「안 함」으로 남지 않는다"


@pytest.mark.parametrize("on_base,word", [("green", "develop 에서 통과"), (None, "develop 에 없음")])
def test_red_of_its_own_fails_without_stopping_the_queue(conn, quick, seen, on_base, word):       # noqa: F811
    """base 에서도 지는 시험이 섞여 있어도 하나가 이 요청 탓이면 이 요청이 실패다. 큐는 같은 패스에서 다음 요청을 민다. 이 요청 탓은 머지
    커밋에서 한 번 더 돌아 또 진 것이다."""
    _commit(quick, "develop", {"t/a": A + "\nred\n", **({"t/b": B + f"\n{on_base}\n"} if on_base else {})})
    _sh(quick, "branch", "other", "develop")
    _commit(quick, "other", {"o.txt": "o\n"})
    _sh(quick, "branch", "-f", "feature", "develop")
    _commit(quick, "feature", {"t/b": B + "\nred\n"})
    dev0 = _sh(quick, "rev-parse", "develop")
    iid, rid = _row(conn)
    _iid2, rid2 = _row(conn, "other")
    out = merge_worker.drain(repo="edge")
    assert (out["merged"], out["failed"], out["stopped"]) == (1, 1, False), out
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "failed" and row["detail"].endswith(TAIL)
    assert f"{merge_worker.MINE_HEAD}tests/test_b.py::test_b({word})" in row["detail"] and "test_a.py" not in row["detail"]
    assert _calls()[:4] == ["--only precheck", R + " 짧은점검", R + " 짧은점검", R]
    assert [(r, v) for r, v, _d in seen["repair"]] == [(rid, "gate_red")]
    assert seen["repair"][0][2] == row["detail"], "수리 세션이 사유를 그대로 받는다"
    assert _no_halt(conn)
    assert tracker.merge_req(conn, rid2)["state"] == "merged"
    assert _sh(quick, "rev-parse", "develop^1") == dev0
    assert len(_logs(conn, iid, "[머지 실패]")) == 1 and _clean(quick)


def test_process_verdict_of_own_red_is_failed(conn, quick, seen):                   # noqa: F811
    _commit(quick, "feature", {"t/b": B + "\nred\n"})
    _iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (False, "failed") and verdict not in merge_worker.HALT_VERDICTS
    assert summary.endswith(TAIL)


def _tests(state, n, lane="짧은점검", at=0):
    return {f"t/{state}{i}": f"{lane}=tests/test_{state}{i}.py::t\n{state}\n" for i in range(at, at + n)}


@pytest.mark.parametrize("state,calls", [("shaky", [R]), ("later", [R, R, R])])
def test_red_that_passes_again_is_merged_and_written_down(conn, quick, seen, state, calls):      # noqa: F811
    """머지 커밋에서 다시 돌아 통과하면 흔들림이다 — 처음에 또 졌어도 한 번 더 돌 때 통과하면 그렇다. 게이트 안에서 넘긴 줄도 함께 적는다."""
    _commit(quick, "feature", {**_tests(state, 1), "flaky": "x\n"})
    iid, rid = _row(conn)
    ok, summary, verdict = merge_worker.process(rid)
    assert (ok, verdict) == (True, "ok"), summary
    assert _calls() == ["--only precheck", *calls]
    assert _sh(quick, "rev-parse", "develop") == seen["gated"][0]["merge"]
    done, = _logs(conn, iid, "[머지 완료]")
    assert f"짧은 점검 빨강 — 다시 도니 통과: tests/test_{state}0.py::t" in done and "에서도 진다" not in done
    assert (rid, "짧은점검", f"tests/test_{state}0.py::t") in _flaky(conn)
    assert seen["repair"] == [] and _no_halt(conn) and _clean(quick) and _again(conn, rid) == {}


def test_flaky_line_of_a_red_gate_is_written_down_when_merged(conn, quick, seen):   # noqa: F811
    """진 게이트의 로그에도 그 안에서 다시 돌아 넘긴 시험이 있을 수 있다 — 머지하면 함께 적는다."""
    _commit(quick, "develop", {"flaky": "x\n", "t/p": P + "\ngreen\n", "t/a": A + "\nred\n"})
    _commit(quick, "feature", {"core.py": "x = 1\n"})
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    assert _flaky(conn) == [(rid, "pytest", "tests/test_f.py::test_f")]


def test_shaky_and_base_red_together_are_merged(conn, quick, seen):                 # noqa: F811
    """이슈 #20830 — 흔들린 시험이 섞였다고 base 탓인 빨강이 이 요청 탓이 되지 않는다."""
    _commit(quick, "develop", {"t/a": A + "\nred\n", **_tests("shaky", 1)})
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    done, = _logs(conn, iid, "[머지 완료]")
    assert f"짧은 점검 빨강 — 다시 도니 통과: tests/test_shaky0.py::t · develop 에서도 진다: {A.partition('=')[2]}" in done
    assert _calls() == ["--only precheck", R + " 짧은점검", R] and _flaky(conn) == [(rid, "짧은점검", "tests/test_shaky0.py::t")]


@pytest.mark.parametrize("files", [_tests("shaky", 1), _tests("shaky", 11), _tests("blind", 1), {"many": "x\n"}, {"nopub": "x\n"}])
def test_own_red_wins_over_everything_else(conn, quick, seen, files):               # noqa: F811
    """이 요청 탓이 하나라도 있으면 나머지가 흔들렸든, 못 쟀든, 안 돌았든 바로 실패다 — 까닭에는 이 요청 탓만 있다."""
    _commit(quick, "feature", {"t/b": B + "\nred\n", **files})
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "failed"
    detail = tracker.merge_req(conn, rid)["detail"]
    assert detail.endswith(f"{merge_worker.MINE_HEAD}tests/test_b.py::test_b(develop 에 없음){TAIL}")
    assert len(seen["repair"]) == 1 and _flaky(conn) == [] and _again(conn, rid) == {} and _clean(quick)


def test_ten_shaky_are_merged_and_eleven_go_back_once(conn, quick, seen):           # noqa: F811
    """11건부터는 한꺼번에 돌 때만 나는 고장일 수 있다 — 다시 서고, 또 11건이면 수리 세션이다. 머지하지 않은 판은 표에 안 적는다."""
    assert gatefail.SHAKY_MAX == 10
    _commit(quick, "feature", _tests("shaky", 11))
    dev0 = _sh(quick, "rev-parse", "develop")
    _iid, rid = _row(conn)
    assert "11건" in _requeued(conn, rid, seen)
    got = _again(conn, rid)
    assert "11건" in got["why"] and len(got["tests"]) == 11 and ["짧은점검", "tests/test_shaky0.py::t"] in got["tests"]
    assert merge_worker.process(rid)[2] == "failed"
    detail = tracker.merge_req(conn, rid)["detail"]
    assert "가리지 못했다(다시 재기 1번 뒤): " in detail and "11건" in detail and detail.endswith(TAIL)
    assert merge_worker.MINE_HEAD not in detail and [v for _r, v, _d in seen["repair"]] == ["gate_red"]
    assert _flaky(conn) == [] and _sh(quick, "rev-parse", "develop") == dev0 and _clean(quick)
    _sh(quick, "checkout", "feature")
    _sh(quick, "rm", "t/shaky10")
    _sh(quick, "commit", "-m", "하나 뺀다")
    _sh(quick, "checkout", "develop")
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok" and len(_flaky(conn)) == 10


@pytest.mark.parametrize("flag,calls,why", [
    ("many", [R, R], "진 시험 이름을 다 못 읽었다"),
    ("norerun", [R], "진 시험 1개를 다시 재지 못했다: 종료코드 1 · [claude-test] 못 잼 · 수집이 깨졌다"),
    ("nopub", [R, R], "안 돈 시험이 있다"),
])
def test_unsure_red_goes_back_once_then_to_repair(conn, quick, seen, flag, calls, why):          # noqa: F811
    """이름을 다 못 읽었거나, 다시 돌기가 못 쟀거나, 선언한 레인이 안 돌았으면 base 가 같은 시험에서 져도 머지하지 않는다. 한 번 다시 서고
    두 번째에는 수리 세션이다."""
    _commit(quick, "develop", {"t/a": A + "\nred\n", flag: "x\n"})
    dev0 = _sh(quick, "rev-parse", "develop")
    _iid, rid = _row(conn)
    assert _requeued(conn, rid, seen) == f"대기: 다시 재기 1/1 — {why}" and _again(conn, rid)["why"] == why
    assert merge_worker.process(rid)[2] == "failed"
    detail = tracker.merge_req(conn, rid)["detail"]
    assert detail.endswith(f"가리지 못했다(다시 재기 1번 뒤): {why}{TAIL}") and seen["repair"] == [(rid, "gate_red", detail)]
    assert _calls() == ["--only precheck", *calls] * 2
    assert _sh(quick, "rev-parse", "develop") == dev0 and _no_halt(conn) and _clean(quick)


def test_one_test_that_could_not_be_measured_keeps_the_rest(conn, quick, seen):     # noqa: F811
    """못 재는 시험 하나가 잰 것을 가리지 않는다 — 흔들림과 base 탓은 갈렸고, 못 잰 하나 때문에 머지만 안 한다."""
    _commit(quick, "develop", {"t/a": A + "\nred\n", **_tests("shaky", 1), **_tests("blind", 1)})
    _iid, rid = _row(conn)
    assert "진 시험 1개를 다시 재지 못했다: [claude-test] 못 잼 · 시한 300초를 넘겼다" in _requeued(conn, rid, seen)
    assert _calls() == ["--only precheck", R + " 짧은점검 짧은점검", R]


def test_red_that_only_collects_when_asked_again_is_not_merged(conn, quick, seen):   # noqa: F811
    """`tests/` 와 이름이 같은 플러그인 시험 파일처럼 함께 모을 때만 지는 파일 — 다시 불러도 안의 시험은 안 돈다. 흔들림이 섞여도 못 잰 것이다."""
    _commit(quick, "feature", {**_tests("idle", 1), **_tests("shaky", 1)})
    dev0 = _sh(quick, "rev-parse", "develop")
    _iid, rid = _row(conn)
    why = "진 시험 1개를 다시 재지 못했다: 다시 불러도 모이기만 하거나 건너뛰어 시험이 안 돌았다"
    assert _requeued(conn, rid, seen) == f"대기: 다시 재기 1/1 — {why}"
    assert merge_worker.process(rid)[2] == "failed" and f"뒤): {why}" in tracker.merge_req(conn, rid)["detail"]
    assert _flaky(conn) == [] and _sh(quick, "rev-parse", "develop") == dev0


def test_unsure_reason_is_never_empty(conn, quick, seen, monkeypatch):              # noqa: F811
    """머지 커밋에서 「없음」이면 못 잰 까닭이 비어 온다 — 그래도 무엇을 못 쟀는지는 말한다."""
    _commit(quick, "feature", {"t/b": B + "\nred\n"})
    monkeypatch.setattr(gatefail, "measure", lambda argv, cwd, names, **kw: ({n: "없음" for n in names}, ""))
    _iid, rid = _row(conn)
    assert _requeued(conn, rid, seen) == "대기: 다시 재기 1/1 — 진 시험 1개를 다시 재지 못했다"
    assert merge_worker.process(rid)[2] == "failed"
    assert tracker.merge_req(conn, rid)["detail"].endswith(f"진 시험 1개를 다시 재지 못했다{TAIL}")


def test_reruns_share_one_time_limit(conn, quick, seen, monkeypatch):               # noqa: F811
    """다시 도는 시간은 다 합쳐 `BASE_RERUN_TIMEOUT_SEC` 안이다 — 남은 만큼만 주고, 없으면 부르지 않는다."""
    now, got, real = [0.0], [], merge_worker._run_gate_cmd
    monkeypatch.setattr(merge_worker, "_clock", lambda: now[0])

    def run(argv, cwd, env, timeout):
        if "--rerun" in argv:
            got.append(timeout)
            now[0] += 350
        return real(argv, cwd=cwd, env=env, timeout=timeout)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", run)
    _commit(quick, "feature", {"t/b": B + "\nred\n"})
    _iid, rid = _row(conn)
    assert "진 시험 1개를 다시 재지 못했다: 다시 도는 시간 600초를 다 썼다" in _requeued(conn, rid, seen)
    assert got == [600, 250] and _clean(quick)


def test_worktree_that_cannot_be_made_for_a_rerun_is_not_measured(conn, quick, seen, monkeypatch):      # noqa: F811
    real = merge_worker._git
    monkeypatch.setattr(merge_worker, "_git", lambda path, *a, **kw: (128, "", "자리가 없다")
                        if a[:2] == ("worktree", "add") and "_base-" in a[3] else real(path, *a, **kw))
    _commit(quick, "develop", {"t/a": A + "\nred\n"})
    _iid, rid = _row(conn)
    assert "임시 워크트리를 못 만들었다: 자리가 없다" in _requeued(conn, rid, seen)


def test_timed_out_lane_names_what_it_was_running(conn, quick, seen):                # noqa: F811
    """시한에 끊긴 레인은 진 이름이 없어 다시 돌 수 없다 — 그래도 그때 돌던 시험과 오래 걸린 시험은 실패 줄과 수리 세션에 간다
    (이슈 #20218: 큐 2549 는 `다시 돌기를 못 했다` 만 남겨 어느 시험을 볼지 몰랐다)."""
    _commit(quick, "develop", {"late": "x\n"})
    _iid, rid = _row(conn)
    _requeued(conn, rid, seen)
    assert merge_worker.process(rid)[2] == "failed" and _calls() == ["--only precheck"] * 2
    detail = tracker.merge_req(conn, rid)["detail"]
    assert ("가리지 못했다(다시 재기 1번 뒤): 진 시험 이름을 다 못 읽었다 · 짧은점검 시한에 끊김 — 돌던 시험 1개: "
            "tests/test_h.py::test_h(29초째) · 오래 걸린 시험: tests/test_s.py::test_s(12초) · 끝난 시험 4개") in detail
    assert seen["repair"][0][2] == detail and detail.endswith(TAIL)


# ── 다시 줄 세우기 ─────────────────────────────────────────────────────

def test_setting_runs_the_gate_once_more_then_merges(conn, quick, seen):            # noqa: F811
    """설정 `gate.shaky` 가 「한 번 더 돈다」면 흔들린 시험만 남은 요청도 한 번 다시 선다. 그다음에는 또 흔들려도 머지한다."""
    defaults.put(conn, "gate.shaky", "again")
    _commit(quick, "develop", {"t/a": A + "\nred\n"})
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok", "흔들린 시험이 없으면 설정과 상관없다"
    _commit(quick, "feature", _tests("shaky", 1))
    _iid, rid = _row(conn)
    assert "tests/test_shaky0.py::t" in _requeued(conn, rid, seen) and _flaky(conn) == []
    assert merge_worker.process(rid)[2] == "ok"
    assert _flaky(conn) == [(rid, "짧은점검", "tests/test_shaky0.py::t")]


def test_unreadable_setting_merges(conn, quick, seen, monkeypatch):                 # noqa: F811
    real = defaults.get

    def get(c, key):
        if key == "gate.shaky":
            raise sqlite3.OperationalError("database is locked")
        return real(c, key)
    monkeypatch.setattr(defaults, "get", get)
    _commit(quick, "feature", _tests("shaky", 1))
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"


def test_mark_is_written_before_the_row_goes_back(conn, quick, seen, monkeypatch):  # noqa: F811
    """거꾸로면 그 사이에 죽은 워커의 요청이 처음부터 다시 서서 끝없이 돈다. 회수된 행의 글에는 다시 섰다는 말이 없다."""
    _commit(quick, "develop", {"many": "x\n", "t/a": A + "\nred\n"})
    _iid, rid = _row(conn)

    def die(*a, **kw):
        raise SystemExit("죽었다")
    with monkeypatch.context() as m, pytest.raises(SystemExit):
        m.setattr(merge_worker, "_wait_held", die)
        merge_worker.process(rid)
    assert tracker.merge_req(conn, rid)["state"] == "running" and _again(conn, rid)["why"]
    tracker.merge_req_mark(conn, rid, "approved", "워커가 멈춰 회수했다 — 다시 집는다")
    assert merge_worker.process(rid)[2] == "failed"


def test_hold_count_is_carried_over_the_second_run(conn, quick, seen):              # noqa: F811
    _commit(quick, "develop", {"many": "x\n", "t/a": A + "\nred\n"})
    _iid, rid = _row(conn)
    tracker.merge_req_mark(conn, rid, "approved", "보류(2/3): 앞 사유")
    assert _requeued(conn, rid, seen).endswith(" · 보류 2/3 유지")


def test_retry_by_a_person_starts_over(conn, quick, seen):                          # noqa: F811
    _commit(quick, "develop", {"many": "x\n", "t/a": A + "\nred\n"})
    _iid, rid = _row(conn)
    _requeued(conn, rid, seen)
    assert merge_worker.process(rid)[2] == "failed" and _again(conn, rid)
    assert tracker.merge_req_mark_if(conn, rid, ("failed",), "approved", "사람이 재시도", clear_bump=True)
    assert _again(conn, rid) == {}
    seen["repair"].clear()
    _requeued(conn, rid, seen)


def test_shaky_of_a_stopped_first_run_is_counted_too(conn, quick, seen):            # noqa: F811
    """짧은 점검에서 멈춘 앞 판과 끝까지 돈 판의 흔들림을 함께 센다 — 여섯과 다섯이면 11건이다."""
    _commit(quick, "feature", {"core.py": "x = 1\n", **_tests("shaky", 6),
                               **{k.replace("shaky", "p"): v for k, v in _tests("shaky", 5, "pytest", 20).items()}})
    _iid, rid = _row(conn)
    assert "11건" in _requeued(conn, rid, seen)
    assert [c for c in _calls() if "--rerun" not in c] == ["", "--no-stop"]


def test_shaky_of_a_stopped_first_run_is_written_when_the_second_is_green(conn, quick, seen):    # noqa: F811
    _commit(quick, "feature", {"core.py": "x = 1\n", "t/a": A + "\nfirst\n"})
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    assert _calls() == ["", R, "--no-stop"] and _flaky(conn) == [(rid, "짧은점검", A.partition("=")[2])]


def test_gate_command_that_cannot_run_is_this_requests_red(conn, quick, seen, monkeypatch):       # noqa: F811
    monkeypatch.setitem(config.MERGE_REPOS["edge"]["quick"], "cmd", ["./no-such-gate"])
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "failed"
    assert tracker.merge_req(conn, rid)["detail"].endswith(TAIL) and _no_halt(conn)


def test_worktree_that_cannot_be_made_is_held_not_red(conn, quick, seen):           # noqa: F811
    """큐가 서지 않는 저장소라, 워크트리를 못 파는 기계 사정을 빨강으로 내면 줄의 요청마다 수리 세션이 뜬다."""
    (quick / ".worktrees").write_text("파일이라 디렉터리를 못 만든다\n")
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "held" and seen["repair"] == []


# ── 전체 시험을 먼저 받는 요청이 짧은 점검에서 멈췄다 ────────────────────────────

@pytest.mark.parametrize("extra,state,again,done", [
    ({}, "merged", [R, R], "develop 에서도 진다"),                                              # 남은 것도 base 탓
    ({"t/p": P + "\nred\n"}, "failed", [R + " pytest", R + " pytest", "--rerun pytest"], "tests/test_p.py::test_p(develop 에 없음)"),
])
def test_stopped_full_test_runs_to_the_end(conn, quick, seen, extra, state, again, done):        # noqa: F811
    """짧은 점검에서 멈춘 전체 시험은 나머지를 안 쟀다 — 그 빨강이 base 탓이면 끝까지 도는 명령으로 다시 돌아 그 결과로 정한다."""
    _commit(quick, "develop", {"t/a": A + "\nred\n"})
    _commit(quick, "feature", {"core.py": "x = 1\n", **extra})
    iid, rid = _row(conn)
    merge_worker.process(rid)
    assert _calls() == ["", R, R, "--no-stop", *again]
    row = tracker.merge_req(conn, rid)
    assert row["state"] == state, row["detail"]
    line, = _logs(conn, iid, "[머지 완료]" if state == "merged" else "[머지 실패]")
    assert done in line and "core.py" in line
    if state == "merged":
        assert _sh(quick, "rev-parse", "develop") == seen["gated"][1]["merge"]
    first, again = seen["before"]
    assert (again["gate_ok"], again["gate_end_at"]) == (None, None), "둘째 게이트가 도는 동안 앞 게이트의 빨강이 남지 않는다"
    assert again["picked_at"] == first["picked_at"]
    assert _no_halt(conn) and _clean(quick)


@pytest.mark.parametrize("took,verdict", [(30, "merged"), (31, "held")])
def test_second_full_run_starts_only_after_a_short_first_one(conn, quick, seen, monkeypatch, took, verdict):      # noqa: F811
    """벽시계 셈(`repo_request_wall`)은 앞 판을 짧은 점검 하나로 센다 — 앞 판이 그보다 길었으면 둘째 판이 유닛 상한을 넘길 수 있어
    보류한다(이슈 #20631)."""
    _commit(quick, "develop", {"t/a": A + "\nred\n"})
    _commit(quick, "feature", {"core.py": "x = 1\n"})
    now = [0.0]
    monkeypatch.setattr(merge_worker, "_clock", lambda: now[0])
    real = merge_worker._run_gate_cmd

    def run(argv, cwd, env, timeout):
        got = real(argv, cwd=cwd, env=env, timeout=timeout)
        if "--rerun" not in argv:
            now[0] += took
        else:
            now[0] += 500                               # base 와 견준 시간은 앞 판의 길이가 아니다
        return got
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", run)
    _iid, rid = _row(conn)
    merge_worker.process(rid)
    row = tracker.merge_req(conn, rid)
    assert row["state"] == ("merged" if verdict == "merged" else "approved"), row["detail"]
    assert ("--no-stop" in _calls()) == (verdict == "merged")
    if verdict == "held":
        assert "앞 판이 오래 걸려" in row["detail"] and seen["repair"] == []


def test_stopped_full_test_that_turns_green_is_merged_as_green(conn, quick, seen):  # noqa: F811
    _commit(quick, "develop", {"t/a": A + "\nonce\n"})
    _commit(quick, "feature", {"core.py": "x = 1\n"})
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "ok"
    assert _calls() == ["", R, R, "--no-stop"]
    done, = _logs(conn, iid, "[머지 완료]")
    assert "초록" in done and "에서도 진다" not in done
    assert tracker.merge_progress_map(conn, [rid])[rid]["gate_ok"] == 1


def test_stopped_full_test_of_its_own_is_not_run_again(conn, quick, seen):          # noqa: F811
    _commit(quick, "feature", {"core.py": "x = 1\n", "t/b": B + "\nred\n"})
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "failed"
    assert _calls() == ["", R, R, R]


# ── 그사이 움직였다 ────────────────────────────────────────────────────

def _while_comparing(monkeypatch, act):
    real = gatefail.measure

    def measure(*a, **kw):
        act()
        return real(*a, **kw)
    monkeypatch.setattr(gatefail, "measure", measure)


@pytest.mark.parametrize("on_base", ["red", "green"])
def test_branch_moving_while_comparing_is_held(conn, quick, seen, monkeypatch, on_base):          # noqa: F811
    """잰 끝과 다른 끝이다 — 올리면 안 잰 커밋이 들어가고, 실패로 내리면 이미 고쳐 온 커밋에 수리 세션이 뜬다."""
    _commit(quick, "develop", {"t/a": A + f"\n{on_base}\n"})
    _sh(quick, "branch", "-f", "feature", "develop")
    _commit(quick, "feature", {"t/a": A + "\nred\n\n"})
    n = []
    _while_comparing(monkeypatch, lambda: (n.append(1), _commit(quick, "feature", {"late.txt": f"{len(n)}\n"})))
    dev0 = _sh(quick, "rev-parse", "develop")
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "held"
    row = tracker.merge_req(conn, rid)
    assert row["state"] == "approved" and "브랜치가 움직였다" in row["detail"]
    assert _sh(quick, "rev-parse", "develop") == dev0 and seen["repair"] == []


def test_base_moving_while_comparing_is_held_and_never_three_way(conn, quick, seen, monkeypatch):  # noqa: F811
    """빨간 채로 올리는 근거는 잰 base 하나다 — base 가 거듭 움직여도 안 잰 조합을 3-way 로 올리지 않는다."""
    _commit(quick, "develop", {"t/a": A + "\nred\n"})
    n = []
    _while_comparing(monkeypatch, lambda: (n.append(1), _commit(
        quick, "develop", {f"m{len(n)}.txt": "m\n"}, "auto-sync m" if len(n) == 1 else "남의 커밋")))
    _iid, rid = _row(conn)
    got = []
    for _ in range(3):
        got.append(merge_worker.process(rid, tracker.merge_req(conn, rid)["detail"])[2])
        assert _sh(quick, "log", "--format=%s", "-1", "develop") in ("auto-sync m", "남의 커밋")
    assert got == ["held", "held", "contention"] and seen["repair"] == [] and _no_halt(conn)


def test_comparison_uses_the_gated_base_not_its_new_tip(conn, quick, seen, monkeypatch):           # noqa: F811
    """게이트 뒤 base 에 고친 커밋이 들어왔다 — 새 끝에서 재면 통과라 이 요청 탓이 된다. 잰 base 로 견주고 다시 게이트한다."""
    _commit(quick, "develop", {"t/a": A + "\nred\n"})
    real = gatefail.parse

    def parse(text):
        _commit(quick, "develop", {"t/a": A + "\ngreen\n"}, "고침")
        monkeypatch.setattr(gatefail, "parse", real)
        return real(text)
    monkeypatch.setattr(gatefail, "parse", parse)
    _iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "held" and seen["repair"] == []
    assert merge_worker.process(rid)[2] == "ok"
    assert _calls() == ["--only precheck", R, R, "--only precheck"]


def test_branch_moving_after_the_choice_is_held(conn, quick, seen, monkeypatch):    # noqa: F811
    """고를 때는 없던 전체 시험 경로가 게이트한 끝에 들었다 — 짧은 점검만 받고 들어가면 안 된다."""
    real, n = merge_worker.full_first_reason, []

    def choose(spec, base, branch):
        why = real(spec, base, branch)
        n.append(why)
        if len(n) == 1:
            _commit(quick, "feature", {"core.py": "x = 1\n"})
        return why
    monkeypatch.setattr(merge_worker, "full_first_reason", choose)
    dev0 = _sh(quick, "rev-parse", "develop")
    iid, rid = _row(conn)
    assert merge_worker.process(rid)[2] == "held"
    assert _calls() == ["--only precheck"] and _sh(quick, "rev-parse", "develop") == dev0
    assert merge_worker.process(rid)[2] == "ok"
    assert _calls() == ["--only precheck", ""]


# ── 연속 빨강과 충돌 ────────────────────────────────────────────────────

def _own_red(conn, quick, iid, n):                             # noqa: F811
    _commit(quick, "feature", {f"n{n}": "x\n"})
    _i, rid = _row(conn, iid=iid)
    assert merge_worker.process(rid)[2] == "failed"
    return rid


def test_third_red_in_a_row_calls_a_person(conn, quick, seen):                      # noqa: F811
    defaults.put(conn, "gate.red_end", "notify")      # 상한에서 사람을 부르는 길을 잰다. 진단과 카드는 test_redfollow(#20837)
    _commit(quick, "feature", {"t/b": B + "\nred\n"})
    iid = tracker.create(conn, "이슈", size="M")
    rids = [_own_red(conn, quick, iid, n) for n in range(3)]
    assert [r for r, _v, _d in seen["repair"]] == rids[:2]
    line, = _logs(conn, iid, "[머지 수리 미발사]")
    assert f"큐 {rids[2]}" in line and "3회" in line
    assert [t for t, _m in seen["notes"]] == ["수리 연속 빨강"] and _no_halt(conn)
    # 다른 이슈의 빨강과 충돌·경합으로 진 행은 안 센다
    other = tracker.create(conn, "다른 이슈", size="M")
    for d in ("충돌: x", "경합: y"):
        r = tracker.merge_req_create(conn, other, "feature", "초록")
        tracker.merge_req_mark(conn, r, "failed", d)
    assert _own_red(conn, quick, other, 3) == seen["repair"][-1][0]


def test_a_merge_in_between_starts_the_count_again(conn, quick, seen):              # noqa: F811
    _commit(quick, "feature", {"t/b": B + "\nred\n"})
    iid = tracker.create(conn, "이슈", size="M")
    for n in range(2):
        _own_red(conn, quick, iid, n)
    _commit(quick, "feature", {"t/b": B + "\ngreen\n"})
    _i, rid = _row(conn, iid=iid)
    assert merge_worker.process(rid)[2] == "ok"
    _commit(quick, "feature", {"t/b": B + "\nred\n"})
    for n in range(2, 4):
        _own_red(conn, quick, iid, n)
    assert len(seen["repair"]) == 4 and _logs(conn, iid, "[머지 수리 미발사]") == []


def _failed(conn, iid, *details):                              # noqa: F811
    """이미 진 요청들 — 글만 다르다."""
    for d in details:
        rid = tracker.merge_req_create(conn, iid, "feature", "초록")
        tracker.merge_req_mark(conn, rid, "failed", d)


OLD_MINE = f"게이트 종료코드 1 — 짧은 점검 · 이 요청 탓: a.py::t(develop 에서 통과){TAIL}"       # 머지 커밋에서 다시 재 보기 전의 글
UNSURE = f"게이트 종료코드 1 — 짧은 점검 · 가리지 못했다(다시 재기 1번 뒤): 안 돈 시험이 있다{TAIL}"


@pytest.mark.parametrize("before,called", [
    ([UNSURE] * 2, False), ([OLD_MINE] * 4, False), ([UNSURE, "충돌: x", "경합: y", OLD_MINE], False),
    ([OLD_MINE] * 5, True), ([UNSURE, "충돌: x", "경합: y", OLD_MINE, UNSURE], True)])
def test_only_own_reds_count_to_three_and_any_failure_to_six(conn, quick, seen, before, called):       # noqa: F811
    """세 번은 이 요청 탓만 센다. 못 가린 것, 충돌, 옛 글로 진 것은 까닭을 가리지 않는 여섯 번에만 든다."""
    defaults.put(conn, "gate.red_end", "notify")      # 상한에서 사람을 부르는 길을 잰다. 진단과 카드는 test_redfollow(#20837)
    _commit(quick, "feature", {"t/b": B + "\nred\n"})
    iid = tracker.create(conn, "이슈", size="M")
    _failed(conn, iid, *before)
    rid = _own_red(conn, quick, iid, 0)
    lines = _logs(conn, iid, "[머지 수리 미발사]")
    assert (len(lines), len(seen["repair"])) == ((1, 0) if called else (0, 1))
    if called:
        assert f"큐 {rid}" in lines[0] and "까닭을 가리지 않고 6회 이어 못 들어갔다" in lines[0] and "사람 판단 필요" in lines[0]
        assert [(t, "6회" in m) for t, m in seen["notes"]] == [("머지 연속 실패", True)]


def test_unsure_red_counts_only_to_six(conn, quick, seen):                          # noqa: F811
    defaults.put(conn, "gate.red_end", "notify")      # 상한에서 사람을 부르는 길을 잰다. 진단과 카드는 test_redfollow(#20837)
    _commit(quick, "develop", {"many": "x\n", "t/a": A + "\nred\n"})
    iid = tracker.create(conn, "이슈", size="M")
    for n in range(6):
        _i, rid = _row(conn, iid=iid)
        assert [merge_worker.process(rid)[2] for _ in range(2)] == ["held", "failed"]
        assert len(seen["repair"]) == min(n + 1, 5)
    line, = _logs(conn, iid, "[머지 수리 미발사]")
    assert "까닭을 가리지 않고 6회" in line


@pytest.mark.parametrize("quick_repo", [True, False])
def test_sixth_conflict_calls_a_person(conn, quick, seen, monkeypatch, quick_repo):              # noqa: F811
    """충돌에는 상한이 없었다 — 풀어 온 것이 또 충돌하기를 되풀이하면 수리 세션이 끝없이 떴다."""
    defaults.put(conn, "gate.red_end", "notify")      # 상한에서 사람을 부르는 길을 잰다. 진단과 카드는 test_redfollow(#20837)
    if not quick_repo:
        monkeypatch.delitem(config.MERGE_REPOS["edge"], "quick")
    _commit(quick, "develop", {"b.txt": "develop 판\n"})
    iid = tracker.create(conn, "이슈", size="M")
    other = tracker.create(conn, "다른 이슈", size="M")
    _failed(conn, other, *["충돌: x"] * 6)
    _failed(conn, iid, *["충돌: x"] * 4)
    for launched in (1, 1):
        _i, rid = _row(conn, iid=iid)
        assert merge_worker.process(rid)[2] == "conflict" and len(seen["repair"]) == launched
    line, = _logs(conn, iid, "[머지 수리 미발사]")
    assert f"큐 {rid}" in line and "까닭을 가리지 않고 6회" in line and _no_halt(conn)


def test_conflict_is_as_before(conn, quick, seen):                                  # noqa: F811
    _commit(quick, "develop", {"b.txt": "develop 판\n"})
    _iid, rid = _row(conn)
    _ok, summary, verdict = merge_worker.process(rid)
    assert verdict == "conflict" and summary.startswith("충돌:") and not summary.endswith(TAIL)
    assert [v for _r, v, _d in seen["repair"]] == ["conflict"] and _calls() == [] and _no_halt(conn)


# ── 정지가 남아 있던 줄 ──────────────────────────────────────────────────

@pytest.mark.parametrize("states,left", [([], False), (["red"], True), (["shaky"], False), (["shaky", "red"], True)])
def test_old_halt_is_released_by_green_only(conn, quick, seen, states, left):       # noqa: F811
    """`[gate.quick]` 을 켜기 전에 걸린 정지 — 그 이슈의 초록 머지가 풀고, base 도 지는 채로 올린 머지는 풀지 않는다. 흔들린 시험만 남은
    머지는 게이트 안의 재실행이 넘긴 초록과 같다(이슈 #20837)."""
    if states:
        _commit(quick, "develop", {f"t/{i}": f"짧은점검=tests/test_{i}.py::t\n{st}\n" for i, st in enumerate(states)})
    iid, rid = _row(conn)
    merge_worker._set_halt(conn, tracker.merge_req(conn, rid), "게이트 종료코드 1")
    assert merge_worker.process(rid)[2] == "ok"
    assert bool(tracker.setting_get(conn, merge_worker.halt_key("edge"), "")) is left


# ── 지시문과 시한 ───────────────────────────────────────────────────────

def test_repair_prompt_says_the_queue_goes_on(conn, quick):                         # noqa: F811
    _iid, rid = _row(conn)
    row = tracker.merge_req(conn, rid)
    text = merge_worker.repair_prompt(row, "gate_red", f"게이트 종료코드 1 — {merge_worker.MINE_HEAD}a.py::t{TAIL}")
    assert "이 요청만 내렸고 큐는 계속 돈다" in text and "머지 커밋에서 다시 돌아도 졌고 develop 에서는 통과하는 시험이다" in text
    assert "정지" not in text and "gate.py --only precheck" in text
    blind = merge_worker.repair_prompt(row, "gate_red", f"게이트 종료코드 1 — {merge_worker.UNSURE_HEAD}안 돈 시험이 있다{TAIL}")
    assert "이 요청만 내렸고 큐는 계속 돈다" in blind and "통과하는 시험이다" not in blind and "정지" not in blind
    assert "한 번 더 돌고도 누구 탓인지 못 가렸다" in blind
    bare = merge_worker.repair_prompt(row, "gate_red", f"게이트를 못 돌렸다 — 짧은 점검{TAIL}")      # 견줄 이름이 없어 다시 돌지 않은 것
    assert "통과하는 시험이다" not in bare and "한 번 더 돌고도" not in bare and "이 브랜치 탓인지부터 가려라" in bare
    clash = merge_worker.repair_prompt(row, "conflict", "충돌: a.py")                # 충돌마다 세션이 전체 시험을 돌지 않게
    assert "충돌을 해결" in clash and "gate.py --only precheck` 를 돌려" in clash


def test_repair_prompt_of_other_repos_is_unchanged(conn):                           # noqa: F811
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    assert merge_worker.repair_prompt(tracker.merge_req(conn, rid), "gate_red", "게이트 종료코드 1") == (
        f"관제소 머지 큐가 브랜치 `feature` 를 `develop` 에 머지하려다 실패했다(이슈 #{iid}).\n\n실패 내용:\n```\n게이트 종료코드 1\n```\n\n"
        "**계약(반드시 지켜라)**: 메인 체크아웃의 `develop` 는 절대 만지지 마라 — 직접 머지하지 말고, develop 를 체크아웃하거나 "
        "push 하지 마라. 수리는 이 브랜치(`feature`)의 워크트리 안에서만 하고, 끝나면 "
        f'`{config.CLI_BIN}/merge-request {iid} feature --green "<무엇이 초록인지>"` 로 큐에 다시 등록해라. 그러면 자동 워커가 '
        "게이트를 다시 돌리고 순서대로 민다 — 직접 머지하면 이 검증을 건너뛰게 된다.\n\n"
        "`bin/esq-test` 는 세션에서 부르면 등록 PC 로 보내진다 — Bash 의 run_in_background 로 부르고 완료 알림을 기다려라. 종료코드 69 는 인프라 실패라 빨강이 아니니 같은 명령을 다시 "
        "불러라.\n\n"
        "할 일: base 와 합친 머지 커밋의 게이트가 red 다. **이 실패로 이 저장소의 머지 큐가 정지했다** — 같은 저장소의 다른 대기 "
        "항목도 밀리지 않고 막혀 있으니 먼저 원인을 가려라. `develop` 자체가 red 인지(그러면 이 브랜치만의 문제가 아니다) 이 "
        "브랜치와의 조합이 red 인지 판정하고, 결과를 이슈에 적어라. 수리했으면 같은 이슈 번호로 재등록해라. 그 행의 큐 게이트가 "
        "초록으로 머지되면 정지가 저절로 풀린다. 사람의 '정지 해제' 버튼도 그대로 있다.")


def test_gate_budget_covers_the_comparison(quick):
    spec = config.merge_repo("edge")
    assert merge_worker.gate_budget(spec) == 60 + merge_worker.BASE_RERUN_TIMEOUT_SEC == 660
    assert merge_worker.repo_gate_budget("edge") == 660
    del spec["quick"]
    assert merge_worker.gate_budget(spec) == 60


def test_pass_takes_the_next_row_only_when_two_gates_fit(conn, quick, seen, monkeypatch):         # noqa: F811
    """끝까지 다시 도는 요청은 짧은 점검에서 멈춘 앞 판과 전체 시험, 그 뒤마다 다시 돌기다 — 그 시간이 안 남았으면 유닛 상한이 도는 요청을 끊기 전에 다음 tick 에
    넘긴다. 첫 행은 늘 집으니 같은 요청이 계속 밀리지 않는다."""
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "gate_timeout", 1200)
    wall = merge_worker.repo_request_wall("edge")
    assert wall == 30 + 1200 + 2 * merge_worker.BASE_RERUN_TIMEOUT_SEC == 2430
    assert merge_worker.merge_local_lease_sec("edge") == wall + 600
    _commit(quick, "develop", {"d.txt": "d\n"})
    _sh(quick, "branch", "other", "develop")
    _commit(quick, "other", {"o.txt": "o\n"})
    _iid, first = _row(conn)
    _iid, second = _row(conn, "other")
    now = [0.0]
    real = merge_worker.process

    def process(rid, *a, **kw):
        now[0] += merge_worker.DRAIN_WALL_SEC - merge_worker.DRAIN_WALL_MARGIN_SEC - wall + 1
        return real(rid, *a, **kw)
    monkeypatch.setattr(merge_worker, "process", process)
    monkeypatch.setattr(merge_worker, "_clock", lambda: now[0])
    out = merge_worker.drain(repo="edge")
    assert (out["merged"], out["deferred"]) == (1, second), out
    assert tracker.merge_req(conn, second)["state"] == "approved"
    assert merge_worker.drain(repo="edge")["merged"] == 1
    monkeypatch.delitem(config.MERGE_REPOS["edge"], "quick")
    assert merge_worker.repo_request_wall("edge") == 1200, "다른 저장소의 셈은 그대로다"


# ── 머지 화면의 시한 ────────────────────────────────────────────────────

def _limit_seen_while_running(conn, quick, monkeypatch):       # noqa: F811
    """게이트 명령이 도는 순간 머지 진행 화면이 말하는 시한 글과, 그 명령에 실제로 걸린 시한(초)."""
    got = []
    real = merge_worker._run_gate_cmd
    _iid, rid = _row(conn)

    def run(argv, cwd, env, timeout):
        if "--rerun" not in argv:
            c = tracker.connect()
            b = merge_progress.band(c, rid)
            c.close()
            got.append((merge_band._run_body(dict(b, late_sec=5), ""), timeout))
        return real(argv, cwd, env, timeout)
    monkeypatch.setattr(merge_worker, "_run_gate_cmd", run)
    merge_worker.process(rid)
    (html, timeout), = got
    return html, timeout


def test_screen_tells_the_limit_of_the_command_that_runs(conn, quick, seen, monkeypatch):         # noqa: F811
    spec = config.MERGE_REPOS["edge"]
    monkeypatch.setitem(spec, "gate_timeout", 1200)
    monkeypatch.setitem(spec["quick"], "timeout", 600)
    html, timeout = _limit_seen_while_running(conn, quick, monkeypatch)
    assert timeout == 600 and "10분 시한 — 넘기면 끊고 보류한다" in html
    lane = merge_lane.gate_html("edge", config.merge_repo("edge"), {"stages": None, "recent": []}, None, None, None, None)
    assert "짧은 점검 시한 10분 · 전체 시험 시한 20분" in lane


def test_screen_tells_the_full_limit_for_a_full_first_request(conn, quick, seen, monkeypatch):     # noqa: F811
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "gate_timeout", 1200)
    _commit(quick, "feature", {"core.py": "x = 1\n"})
    html, timeout = _limit_seen_while_running(conn, quick, monkeypatch)
    assert timeout == 1200 and "20분 시한 — 넘기면 끊고 보류한다" in html
