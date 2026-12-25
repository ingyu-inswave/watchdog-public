"""API 구동기의 상자 안에서 부르는 `handoff-relay`(이슈 #20643) — `relay.relay_box` 와 `bin/relay-guard mine|heir`.

저장소와 git 은 진짜이고 관제소의 답만 흉내 낸다. 거부면 관제소를 안 부르거나(여기서 잰 것, rc 2) 저장한 판이 그대로다(rc 4)."""
import json
import os
import re
import subprocess
import types
import urllib.parse

import pytest

import console
import issues
import tracker
from helpers import LiveConsole
from test_relay_http import OLD, OLD_SID, _cli, _Done, _load_relay, stub  # noqa: F401 — stub 은 픽스처다

LINES = "발사    bbbb2222 「#7 이을 일」\n원장    등재\n"
MINE = {"issues": [{"id": 3, "origin": "commit", "state": "doing"}, {"id": 5, "origin": "launch", "state": "done"},
                   {"id": 7, "origin": "launch", "state": "doing"}, {"id": 9, "origin": "attach", "state": "doing"}]}


def git(cwd, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@x.example", *a], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def box(monkeypatch, tmp_path, capsys):
    """인계문을 저장한 상자 하나. `run(*옵션)` 이 (rc, 표준출력, 표준에러)를 주고 `asked` 에 관제소를 부른 것이 쌓인다."""
    for k in ("GIT_AUTHOR", "GIT_COMMITTER"):
        monkeypatch.setenv(k + "_NAME", "t")
        monkeypatch.setenv(k + "_EMAIL", "t@x.example")
    relay = _load_relay()
    d = tmp_path / "work"
    d.mkdir()
    git(d, "init", "-q", "-b", "main")
    (d / "a.txt").write_text("one\n")
    git(d, "add", ".")
    git(d, "commit", "-qm", "처음")
    git(d, "switch", "-qc", "feat")
    (d / "HANDOFF.md").write_text("# HANDOFF — 이을 일 (feat 에서 계속)\n합격선\n", encoding="utf-8")
    (tmp_path / "name").write_text("#7 2회 이을 일\n", encoding="utf-8")
    for k, v in {"WATCHDOG_DRIVER": "api", "WATCHDOG_NAME_FILE": str(tmp_path / "name"), "CLAUDE_CODE_SESSION_ID": OLD_SID}.items():
        monkeypatch.setenv(k, v)
    b = types.SimpleNamespace(dir=d, relay=relay, asked=[], logs=[], mine=_Done(0, json.dumps(MINE)), heir=_Done(0, LINES))

    def run(argv, **kw):
        if argv[0] != "/bin/relay-guard-stub":
            return subprocess.run(argv, **kw)
        b.asked.append((argv[1:], kw))
        got = {"mine": b.mine, "heir": b.heir}[argv[1]]
        if isinstance(got, Exception):
            raise got
        return got
    monkeypatch.setattr(relay, "GUARD_CLI", "/bin/relay-guard-stub")
    monkeypatch.setattr(relay, "subprocess", types.SimpleNamespace(
        run=run, SubprocessError=subprocess.SubprocessError, TimeoutExpired=subprocess.TimeoutExpired, DEVNULL=subprocess.DEVNULL))
    monkeypatch.setattr(relay, "append_log", lambda line, path=None: b.logs.append(line))
    monkeypatch.setattr(relay, "launch", lambda *a, **k: pytest.fail("상자 안에서 세션을 띄우려 했다"))
    monkeypatch.setattr(relay, "schedule_stop", lambda *a, **k: pytest.fail("상자 안에서 정지를 예약했다"))

    def call(*args):
        rc = relay.main(["--cwd", str(d), *args])
        out = capsys.readouterr()
        return rc, out.out, out.err
    b.run = call
    b.ref = lambda: git(d, "for-each-ref", "refs/handoff/")
    assert call("save")[0] == 0 and b.ref()
    return b


def held(b, got, rc, why, asked=()):
    """거부다. 까닭을 말하고, `asked` 까지만 묻고, 저장한 판이 남아 다시 부를 수 있다."""
    assert got[0] == rc and why in got[2] and "그대로 둔다" in got[2], got
    assert [a[0][0] for a in b.asked] == list(asked) and "발사 " not in got[1]


def test_one_call_carries_the_commit_and_the_note(box):
    rc, out, err = box.run("--goal", "합격선 하나")
    assert rc == 0, err
    (mine, _), (heir, kw) = box.asked
    assert mine == ["mine", OLD] and heir == ["heir", "7"]              # 커밋으로 붙은 것과 끝난 것은 주 이슈가 아니다
    sent = json.loads(kw["input"])
    assert sent["branch"] == "feat" and sent["head"] == git(box.dir, "rev-parse", "HEAD") and "name" not in sent
    assert sent["handoff"] == (box.dir / "HANDOFF.md").read_text(encoding="utf-8")
    assert "합격선 하나" in sent["prompt"] and "3세대" in sent["prompt"] and str(box.dir) in sent["prompt"]
    assert out.endswith(LINES) and box.ref()                            # 저장한 판은 감독이 가져간다. 여기서 지우지 않는다
    assert kw["timeout"] == box.relay.HEIR_TIMEOUT_SEC and len(box.logs) == 1


def test_limits_match_the_console():
    relay = _load_relay()
    assert relay.HANDOFF_MAX == issues.HEIR_MAX["handoff"]
    guard = int(re.search(r"^HEIR_TIMEOUT_SEC = (\d+)", open(os.path.join(os.path.dirname(issues.__file__), "bin", "relay-guard"),
                                                             encoding="utf-8").read(), re.M)[1])
    assert 120 < guard < relay.HEIR_TIMEOUT_SEC                         # 중계의 시한(120초)이 먼저 말한다


# ── 여기서 재는 것 — 관제소를 안 부른다 ───────────────────────

def test_uncommitted_work_is_not_left_behind(box):
    (box.dir / "new.txt").write_text("x")
    held(box, box.run(), 2, "커밋하지 않은 것이 1개")
    (box.dir / "new.txt").unlink()
    (box.dir / "a.txt").write_text("two\n")
    held(box, box.run(), 2, "커밋하지 않은 것이 1개")
    assert box.ref()


def test_a_detached_head(box):
    git(box.dir, "checkout", "-q", "--detach")
    held(box, box.run(), 2, "떨어진 HEAD")


def test_a_note_that_was_not_saved(box):
    with open(box.dir / "HANDOFF.md", "a", encoding="utf-8") as f:
        f.write("더\n")
    held(box, box.run(), 2, "handoff-relay save")
    (box.dir / "HANDOFF.md").unlink()
    held(box, box.run(), 2, "handoff-relay save")


def test_a_tracked_note_must_be_committed(box):
    git(box.dir, "add", "-f", "HANDOFF.md")
    held(box, box.run(), 2, "추적하고 있고")
    git(box.dir, "commit", "-qm", "인계문")
    assert box.run()[0] == 0


@pytest.mark.parametrize("raw, why", [(b"a" * (64 * 1024 + 1), "64KB"), (b"\xff\xfe\n", "UTF-8")], ids=["long", "not-utf8"])
def test_a_note_the_console_would_not_take(box, raw, why):
    (box.dir / "HANDOFF.md").write_bytes(raw)
    assert box.run("save", "-m", "[#7] 인계")[0] == 0
    held(box, box.run(), 2, why)


def test_outside_a_repository(box, tmp_path):
    (tmp_path / "plain").mkdir()
    held(box, box.run("--cwd", str(tmp_path / "plain")), 2, "git 저장소가 아니다")


def test_without_a_session_id_or_a_console(box, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(box.relay, "GUARD_CLI", "")
        held(box, box.run(), 2, "관제소를 찾지 못했다")
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID")
    held(box, box.run(), 2, "세션 id 가 없다")


@pytest.mark.parametrize("args, why", [(("--ledger", "7"), "--ledger"), (("--model", "opus"), "--model"), (("--effort", "high"), "--effort"),
                                       (("--name", "batch-edge-push"), "--name"),
                                       (("--no-stop",), "--no-stop"), (("--delay", "5"), "--delay")])
def test_options_the_box_does_not_take(box, args, why):
    rc, _out, err = box.run(*args)
    assert rc == 2 and why in err and box.asked == [] and box.ref()


# ── 관제소의 답 ─────────────────────────────────────────

def test_no_open_issue(box):
    box.mine = _Done(0, json.dumps({"issues": MINE["issues"][:2]}))
    held(box, box.run(), 2, "열린 이슈가 없어", ["mine"])


@pytest.mark.parametrize("mine", [_Done(2, "", "연결이 안 된다"), _Done(1, "상자에서 못 읽는다"), _Done(0, "{}"), OSError("없다")])
def test_when_the_issue_cannot_be_asked(box, mine):
    """못 물은 것을 「이슈가 없다」고 하면 세션이 일을 그만둔다."""
    box.mine = mine
    held(box, box.run(), 4, "못 물어봤다", ["mine"])


def test_the_console_refuses(box):
    box.heir = _Done(1, "refused: #7 산 세션 cccc3333 이 있다\n")
    held(box, box.run(), 4, "산 세션 cccc3333", ["mine", "heir"])
    assert box.ref() and box.logs[0].startswith("REFUSED")


@pytest.mark.parametrize("heir", [_Done(2, "", "timed out"), subprocess.TimeoutExpired("x", 140), OSError("없다")])
def test_an_answer_that_was_not_heard(box, heir):
    """떴을 수도 있다. 판을 남기고, 다시 부르면 된다고 말한다. 다시 부르면 같은 것을 보낸다."""
    box.heir = heir
    held(box, box.run(), 4, "그대로 다시 부르면", ["mine", "heir"])
    assert box.ref() and box.logs[0].startswith("UNHEARD")
    box.heir = _Done(0, LINES)
    assert box.run()[0] == 0 and box.asked[1][1]["input"] == box.asked[3][1]["input"]


def test_dry_run_launches_nothing(box):
    rc, out, _err = box.run("--dry-run")
    assert rc == 0 and "dry-run" in out and "브랜치 feat" in out and [a[0][0] for a in box.asked] == ["mine"] and box.ref()


def test_outside_the_box_the_old_way_stands(box, monkeypatch):
    """환경변수가 `api` 가 아니면 이 길로 안 온다."""
    monkeypatch.setattr(box.relay, "relay_box", lambda *a: pytest.fail("상자의 길로 왔다"))
    monkeypatch.setattr(box.relay, "load_job_state", lambda *a, **k: {"name": "판 2", "respawnFlags": []})
    monkeypatch.setattr(box.relay, "agents_rows", lambda *a, **k: [])
    for v in ("", "claude"):
        monkeypatch.setenv("WATCHDOG_DRIVER", v)
        assert box.run("--dry-run")[0] == 0


# ── bin/relay-guard mine · heir ──────────────────────────

def test_mine_prints_the_answer(monkeypatch, capsys):
    """콘솔의 진짜 답에서 상자가 주 이슈를 고른다. 상자의 중계가 막은 것(글로 된 403)은 거절이다."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    conn = tracker.connect()
    iid = tracker.create(conn, "이을 일", size="M")
    tracker.add_session(conn, iid, "x", OLD_SID, OLD)
    conn.close()
    with LiveConsole() as lc:
        rc, out, err = _cli(monkeypatch, capsys, "mine", OLD, base=lc.base)
        assert rc == 0 and [r["id"] for r in json.loads(out)["issues"]] == [iid], err
        assert _load_relay().box_issue(OLD, lambda argv, **kw: _Done(0, out)) == (iid, "")
        monkeypatch.setattr(issues, "handle_session_issues_api", lambda *a, **k: (403, "이 세션의 것이 아니다\n"))
        assert _cli(monkeypatch, capsys, "mine", OLD, base=lc.base)[:2] == (1, "이 세션의 것이 아니다\n")


def heir(stub, monkeypatch, capsys, raw, *args):  # noqa: F811
    monkeypatch.setattr("sys.stdin", types.SimpleNamespace(read=lambda: raw))
    return _cli(monkeypatch, capsys, "heir", *(args or ("7",)), base=stub[0])


def test_heir_posts_the_cells_and_prints_the_lines(stub, monkeypatch, capsys):  # noqa: F811
    seen = stub[1]
    seen["body"] = json.dumps({"ok": True, "new_id8": "bbbb2222", "lines": LINES.splitlines()})
    raw = json.dumps({"branch": "feat", "head": "a" * 40, "prompt": "이어\n받아라", "goal": "", "handoff": "# 인계\n"})
    assert heir(stub, monkeypatch, capsys, raw) == (0, LINES, "")
    path, body, token, src = seen["reqs"][0]
    assert (path, token, src) == ("/api/issues/7/relay", "t0ken", "cli:relay-guard")
    assert urllib.parse.parse_qs(body) == {"branch": ["feat"], "head": ["a" * 40], "prompt": ["이어\n받아라"], "handoff": ["# 인계\n"]}


@pytest.mark.parametrize("status, body, rc, where", [
    (409, '{"ok": false, "msg": "refused: 산 세션"}', 1, 1), (403, "이 세션의 이슈가 아니다\n", 1, 1), (413, "너무 길다", 1, 1),
    (502, "관제소에 못 닿았다", 2, 2), (500, '{"ok": false, "msg": "저장소 오류"}', 2, 2), (200, "엉뚱한 글", 2, 2)])
def test_heir_tells_a_refusal_from_an_unheard_answer(stub, monkeypatch, capsys, status, body, rc, where):  # noqa: F811
    """거절(1)이면 안 떴고, 못 들은 것(2)이면 떴을 수 있다."""
    stub[1].update(status=status, body=body)
    got = heir(stub, monkeypatch, capsys, '{"branch": "feat"}')
    said = json.loads(body)["msg"] if body.startswith("{") else body.strip()
    assert got[0] == rc and said in got[where] and got[3 - where] == ""


@pytest.mark.parametrize("raw, args", [("엉뚱", ()), ("[]", ()), ('{"a": 1}', ()), ("{}", ("x",)), ("{}", ("7", "8"))])
def test_heir_usage(stub, monkeypatch, capsys, raw, args):  # noqa: F811
    assert heir(stub, monkeypatch, capsys, raw, *args)[0] == 2 and stub[1]["reqs"] == []
