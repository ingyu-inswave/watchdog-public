"""팀 콘솔 P5 Task 10 — 제출자 실행기의 팀 게이트 `gate`(이슈 #1161, 하위 설계 4 의 5.2·5.3·7.1).

진짜 git 으로 잰다 — `tmp_path` 에 bare 저장소(`origin`)와 클론(머지 실행기 체크아웃 `hub`, 제출자 PC `sub`)을 만들고
(네트워크 0), 머지 실행기의 진짜 준비(`do_prepare`)가 올린 M bundle 을 제출자 실행기가 받아 게이트를 돈다. 잰다:
- 판정은 개인 큐와 같은 규칙이다 — 종료코드 0 이고 선언의 `marks` 가 모두 출력에 있어야 초록. 출력 꼬리에는 표식 줄이
  실린다(콘솔이 꼬리에서 표식을 다시 잰다).
- 시간 초과는 인프라 실패다.
- 게이트 프로세스 환경에서 콘솔 자리·토큰 다섯 이름을 지운다.
- 게이트 명령은 `origin/<base>` 커밋본 선언(`[submit]`)에서 온다 — 체크아웃이나 M 의 선언이 아니다(preflight F3).
- 게이트 워크트리(`.worktrees/_gate-s<n>`)와 ref(`refs/watchdog/gate/s<n>`)는 끝나면 지운다. 개인 develop 은 그대로다.
- 실행기 설정 `[gate] where = "remote"` 여도 팀 게이트는 로컬로 돌고 꼬리 머리에 그 한 줄을 싣는다(R3).

라이브 자리를 건드리지 않는다 — 락·bundle 자리는 autouse 가 `tmp_path` 로 돌리고(conftest 와 겹친다), git 전역 설정은
빈 임시 파일이다. 게이트 명령은 선언에 적은 작은 `sh -c` 다(진짜 게이트·docker 0).
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pytest

import executor
import merge_bundles
import merge_worker
import team_merge_exec
from test_team_merge_exec_land import FakeClient, _bundle_api, _commit, _prep, _sh, _submission, _worktrees  # noqa: E402
from test_team_merge_exec_land import world  # noqa: E402,F401 — 픽스처

API = merge_bundles.API
SCRUBBED = ("CLAUDE_CONFIG_DIR", "CLAUDE_JOB_DIR", "WATCHDOG_TOKEN", "WATCHDOG_TOKEN_FILE", "WATCHDOG_OPS")


@pytest.fixture(autouse=True)
def _isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(team_merge_exec, "TEAM_LOCK_PATH", str(tmp_path / "locks" / "merge-team.lock"))
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "locks" / "merge-worker.lock"))
    monkeypatch.setattr(merge_bundles, "BUNDLE_DIR", str(tmp_path / "bundles"))
    gitconfig = tmp_path / "gitconfig"
    gitconfig.write_text("")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"),
                 ("GIT_COMMITTER_NAME", "t"), ("GIT_COMMITTER_EMAIL", "t@t")):
        monkeypatch.setenv(k, v)


def _manifest(script, marks=("alpha", "beta"), timeout=None):
    lines = ['schema = 1', '', '[repo]', 'base = "develop"', '', '[gate]', 'cmd = ["bin/personal-gate"]', '',
             '[submit]', f'gate = ["sh", "-c", {_toml_str(script)}]',
             'marks = [' + ", ".join(_toml_str(m) for m in marks) + ']']
    if timeout is not None:
        lines.append(f"timeout = {int(timeout)}")
    return "\n".join(lines) + "\n"


def _toml_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _publish_manifest(world, text):
    """origin develop 에 선언 커밋 하나."""
    seed = world["seed"]
    _sh(seed, "pull", "-q", "--ff-only", "origin", "develop")
    os.makedirs(seed / ".watchdog", exist_ok=True)
    (seed / ".watchdog" / "repo.toml").write_text(text)
    _sh(seed, "add", ".watchdog/repo.toml")
    _sh(seed, "commit", "-q", "-m", "manifest")
    _sh(seed, "push", "-q", "origin", "develop")


def _m_ready(world, sid=1, *files):
    """제출 하나를 머지 실행기에서 진짜로 준비(`do_prepare`)하고, 올린 M bundle 을 받을 대역 클라이언트까지 →
    (M, 제출자 게이트 설정, 대역 클라이언트)."""
    head, src, path = _submission(world, sid, *files)
    hub_client = FakeClient({_bundle_api(sid): path})
    state, result = team_merge_exec.do_prepare(_prep(sid, head, src), world["conf"], hub_client)
    assert state == "done" and result.get("prepared"), result
    [(up_path, data)] = hub_client.uploads
    assert up_path.startswith(f"{API}/{sid}/m?")
    mfile = world["tmp"] / f"s{sid}-m.bundle"
    mfile.write_bytes(data)
    conf = {"repos": {"r1": str(world["sub"])}, "gate": {"where": "local", "max_parallel": 1}}
    return result["m_sha"], conf, FakeClient({f"{API}/{sid}/m": mfile})


def _gate(sid, m, deadline=5400):
    return {"submission": sid, "repo": "r1", "base": "develop", "m_sha": m, "deadline": deadline}


def _gate_refs(repo):
    return _sh(repo, "for-each-ref", "--format=%(refname)", "refs/watchdog/gate")


def test_gate_green_needs_exit0_and_all_marks(world, tmp_path):
    """종료코드 0 이고 표식이 모두 있으면 초록 — 결과 꼴 `verdict`·`sha`·`tail`·`secs`·`where`. 표식 줄이 출력 앞쪽에
    있어도 꼬리에 실린다(콘솔이 꼬리에서 표식을 다시 잰다). 표식이 다 있어도 종료코드가 0 이 아니면 빨강."""
    rc = tmp_path / "rc"
    rc.write_text("0")
    noise = "yes noise-noise | head -n 2500"
    _publish_manifest(world, _manifest(f"echo alpha-line; {noise}; echo beta-line; exit $(cat {rc})"))
    m, conf, client = _m_ready(world)
    state, result = team_merge_exec.do_gate(_gate(1, m), conf, client)
    assert state == "done", result
    assert set(result) == {"verdict", "sha", "tail", "secs", "where", "manifest"}
    assert result["verdict"] == "green" and result["sha"] == m and result["where"] == "local"
    # 게이트가 돈 선언 — origin/develop 커밋본 그대로(콘솔이 이 원문으로 표식을 다시 잰다, 최종 리뷰 I-3)
    hub = world["hub"]
    _sh(hub, "fetch", "-q", "origin", "develop")
    assert result["manifest"] == {"sha": _sh(hub, "rev-parse", "origin/develop"),
                                  "text": _sh(hub, "show", "origin/develop:.watchdog/repo.toml") + "\n"}
    assert isinstance(result["secs"], int) and result["secs"] >= 0
    assert "alpha-line" in result["tail"] and "beta-line" in result["tail"]
    assert len(result["tail"]) < 20000, "꼬리는 출력 전체가 아니다"
    assert client.downloads == [f"{API}/1/m"], "재게이트 횟수는 싣지 않는다 — 콘솔이 지금 M 을 준다(per ruling F8)"
    ok, _line = merge_worker.gate_verdict({"gate_marks": ["alpha", "beta"]}, result["tail"], 0)
    assert ok, "콘솔이 꼬리로 다시 재도 초록이다"
    rc.write_text("1")
    state, result = team_merge_exec.do_gate(_gate(1, m), conf, client)
    assert (state, result["verdict"]) == ("done", "red")
    assert "종료코드 1" in result["tail"].splitlines()[-1]


def test_gate_red_on_missing_mark(world):
    """종료코드 0 이어도 표식 하나가 없으면 빨강 — 꼬리 끝 줄이 그 표식을 짚는다."""
    _publish_manifest(world, _manifest("echo alpha-line; exit 0"))
    m, conf, client = _m_ready(world)
    state, result = team_merge_exec.do_gate(_gate(1, m), conf, client)
    assert (state, result["verdict"], result["sha"]) == ("done", "red", m)
    assert "'beta'" in result["tail"].splitlines()[-1]


def test_gate_timeout_is_infra(world):
    """선언의 `[submit] timeout` 을 넘기면 그룹째 거두고 인프라 실패 — 빨강이 아니다."""
    _publish_manifest(world, _manifest("echo alpha; sleep 30; echo beta", timeout=1))
    m, conf, client = _m_ready(world)
    t0 = time.monotonic()
    state, result = team_merge_exec.do_gate(_gate(1, m), conf, client)
    assert time.monotonic() - t0 < 20
    assert (state, result["verdict"]) == ("done", "infra")
    assert "제한 시간" in result["tail"].splitlines()[-1]
    assert not (world["sub"] / ".worktrees" / "_gate-s1").exists()


def test_gate_deadline_caps_timeout(world):
    """페이로드 `deadline`(콘솔이 정한 게이트 기한, 임대 = 기한 + 600초)이 선언 timeout 보다 짧으면 기한이 상한이다."""
    _publish_manifest(world, _manifest("echo alpha; sleep 30; echo beta", timeout=5400))
    m, conf, client = _m_ready(world)
    state, result = team_merge_exec.do_gate(_gate(1, m, deadline=1), conf, client)
    assert (state, result["verdict"]) == ("done", "infra")


def test_gate_lease_extended_to_declared_timeout_lifts_payload_deadline(world):
    """선언을 읽은 뒤 `report_lease(선언 timeout)` 로 콘솔 임대를 늘린다 — 콘솔이 받았으면(참) 페이로드 `deadline`(콘솔
    사본으로 정한 기한, 옛 사본이면 1200초)이 시한을 줄이지 않는다. 받지 못했으면(거짓) 지금처럼 기한이 상한이다."""
    _publish_manifest(world, _manifest("echo alpha; sleep 2; echo beta", timeout=4321))
    m, conf, client = _m_ready(world)
    asked = []
    state, result = team_merge_exec.do_gate(_gate(1, m, deadline=1), conf, client,
                                            report_lease=lambda t: asked.append(t) or True)
    assert (state, result["verdict"], asked) == ("done", "green", [4321])
    state, result = team_merge_exec.do_gate(_gate(1, m, deadline=1), conf, client,
                                            report_lease=lambda t: False)
    assert (state, result["verdict"]) == ("done", "infra")


def test_executor_gate_lease_report(monkeypatch):
    """실행기의 임대 연장 — `started` 를 선언 timeout + 600초로 다시 보고하고, 콘솔이 `started` 로 받았을 때만 참.
    닿지 못하거나(예외) 끝난 일(`cancelled`)이면 거짓 — 게이트는 페이로드 기한을 지킨다."""
    sent, replies = [], [{"state": "started"}, {"state": "cancelled"}, OSError("down")]

    class Fake:
        def __init__(self, conf):
            pass

        def report(self, wid, state, result, lease_sec=None):
            sent.append((wid, state, lease_sec))
            r = replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r
    monkeypatch.setattr(executor, "Client", Fake)
    assert executor._report_gate_lease({}, 9, 5400) is True
    assert executor._report_gate_lease({}, 9, 5400) is False
    assert executor._report_gate_lease({}, 9, 5400) is False
    assert executor._report_gate_lease({}, None, 5400) is False
    assert sent == [(9, "started", 6000)] * 3


def test_gate_env_scrubbed(world, tmp_path, monkeypatch):
    """게이트 프로세스 환경에서 콘솔 자리·토큰 다섯 이름을 지운다. 다른 변수는 남는다(대조)."""
    for k in SCRUBBED:
        monkeypatch.setenv(k, f"secret-{k}")
    monkeypatch.setenv("KEEP_ME_GATE", "kept")
    out = tmp_path / "gate-env.txt"
    _publish_manifest(world, _manifest(f"env > {out}; echo alpha beta"))
    m, conf, client = _m_ready(world)
    state, result = team_merge_exec.do_gate(_gate(1, m), conf, client)
    assert (state, result["verdict"]) == ("done", "green")
    names = {ln.split("=", 1)[0] for ln in out.read_text().splitlines() if "=" in ln}
    assert "KEEP_ME_GATE" in names
    assert not names & set(SCRUBBED), names & set(SCRUBBED)
    assert os.environ["WATCHDOG_TOKEN"] == "secret-WATCHDOG_TOKEN", "실행기 자신의 환경은 그대로다"


def test_gate_reads_spec_from_origin_base_not_worktree(world):
    """게이트 명령은 `origin/<base>` 커밋본 선언에서 — 제출이 바꾼 선언(M 의 트리·제출자 개인 develop)이나 체크아웃의
    커밋 안 한 선언이 아니다(per ruling F3: `git show` → `validate_manifest` → `submit_of`)."""
    _publish_manifest(world, _manifest("echo from-origin alpha beta"))
    sub_manifest = _manifest("echo from-submission alpha beta")
    m, conf, client = _m_ready(world, 1, ("mine.txt", None), (".watchdog/repo.toml", sub_manifest))
    sub = world["sub"]
    assert "from-submission" in (sub / ".watchdog" / "repo.toml").read_text(), "제출자 체크아웃은 바뀐 선언이다"
    (sub / ".watchdog" / "repo.toml").write_text(_manifest("echo from-worktree alpha beta"))
    state, result = team_merge_exec.do_gate(_gate(1, m), conf, client)
    assert (state, result["verdict"]) == ("done", "green"), result
    assert "from-origin" in result["tail"]
    assert "from-submission" not in result["tail"] and "from-worktree" not in result["tail"]


def test_gate_cleans_worktree_and_ref(world):
    """초록·빨강·실패 어느 길에서도 게이트 워크트리와 `refs/watchdog/gate/s<n>` 를 지운다. 개인 develop 과 체크아웃
    위치는 움직이지 않는다. 앞 실행이 남긴 잔재(ref·워크트리)가 있어도 다시 돈다."""
    _publish_manifest(world, _manifest("echo alpha beta; test -f mine.txt"))
    m, conf, client = _m_ready(world)
    sub = world["sub"]
    before = (_sh(sub, "rev-parse", "refs/heads/develop"), _sh(sub, "symbolic-ref", "HEAD"))
    # 앞 실행이 죽으며 남긴 잔재
    _sh(sub, "update-ref", "refs/watchdog/gate/s1", before[0])
    _sh(sub, "worktree", "add", "-q", "--detach", str(sub / ".worktrees" / "_gate-s1"), before[0])
    state, result = team_merge_exec.do_gate(_gate(1, m), conf, client)
    assert (state, result["verdict"]) == ("done", "green"), result
    assert _gate_refs(sub) == "" and len(_worktrees(sub)) == 1
    assert not (sub / ".worktrees" / "_gate-s1").exists()
    assert (_sh(sub, "rev-parse", "refs/heads/develop"), _sh(sub, "symbolic-ref", "HEAD")) == before
    # 받은 M 의 끝이 페이로드 m_sha 와 다르면 실패 — 그래도 지운다.
    other = _commit(world["other"], "other.txt")
    state, result = team_merge_exec.do_gate(_gate(1, other), conf, client)
    assert state == "failed" and "m_sha" in result["error"]
    assert _gate_refs(sub) == "" and len(_worktrees(sub)) == 1


def test_gate_remote_where_runs_local(world, capsys):
    """실행기 설정 `[gate] where = "remote"` 여도 팀 게이트는 로컬로 돈다 — 꼬리 머리 한 줄과 실행기 로그 한 줄(R3)."""
    _publish_manifest(world, _manifest("echo alpha beta"))
    m, conf, client = _m_ready(world)
    conf["gate"]["where"] = "remote"
    state, result = team_merge_exec.do_gate(_gate(1, m), conf, client)
    assert (state, result["verdict"], result["where"]) == ("done", "green", "local")
    assert result["tail"].splitlines()[0] == team_merge_exec.GATE_LOCAL_ONLY
    assert team_merge_exec.GATE_LOCAL_ONLY in capsys.readouterr().err
    conf["gate"]["where"] = "local"
    assert team_merge_exec.GATE_LOCAL_ONLY not in team_merge_exec.do_gate(_gate(1, m), conf, client)[1]["tail"]


def test_executor_runs_gate(world, monkeypatch):
    """실행기 배선 — `gate` 를 받고(`check` 통과) 처리기가 `do_gate(페이로드, 설정, Client)` 다. 임대는 기한 + 600초."""
    assert "gate" in executor.DAEMON_KINDS
    assert executor.check({"kind": "gate", "payload": {}}, world["conf"]) is None
    assert executor._lease_sec("gate", {"deadline": 5400}) == 6000
    seen = []

    class Fake:
        def __init__(self, conf):
            pass

        def report(self, wid, state, result, lease_sec=None):
            seen.append((wid, state, lease_sec, result))
            return {}
    monkeypatch.setattr(executor, "Client", Fake)
    got = {}
    monkeypatch.setattr(team_merge_exec, "do_gate", lambda p, conf, client, report_lease=None: (
        got.update(work=p.get(executor._WORK_KEY), lease=report_lease),
        ("done", {"verdict": "green", "sha": p["m_sha"], "tail": "ok", "secs": 1, "where": "local"}))[1])
    j = executor.Journal(executor.JOURNAL)
    executor.run_one({"id": 401, "kind": "gate", "payload": _gate(1, "ab" * 20)}, world["conf"], j, Fake(None))
    assert [(w, s, lease) for w, s, lease, _r in seen] == [(401, "started", 6000), (401, "done", None)]
    assert got["work"] == 401 and got["lease"] is not None    # 임대 연장 몫이 그 일 번호로 묶여 넘어간다
    assert seen[-1][3]["verdict"] == "green"
    assert executor._call("gate", {"repo": "nope"}, world["conf"])[0] == "failed"
