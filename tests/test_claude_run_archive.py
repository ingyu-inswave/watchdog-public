"""잡 폴더 보관 자리 되읽기(이슈 #2134) — `jobs/` 에서 `jobs-archive/` 로 옮긴 잡도 관제소가 읽는지.

잡 폴더·보관 자리는 conftest 가 `tmp_path/jobs`·`tmp_path/jobs-archive` 로 돌린다 — 라이브 `~/.claude` 는 안 읽는다.
"""
import datetime as dt
import importlib.util
import json
import os

import claude_run
import sessionlist
import sessionwake

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location("plugin_relay_archive", os.path.join(WD, "claude-plugin", "lib", "relay.py"))
relay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(relay)

ID = "abcd1234"


def _now_z(hours_ago=1):
    t = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _job(root, id8=ID, name="세션 이름", state="done", timeline=("working", "done")):
    d = root / id8
    d.mkdir(parents=True)
    (d / "state.json").write_text(json.dumps(
        {"state": state, "name": name, "sessionId": "s-" + id8, "createdAt": _now_z(2), "updatedAt": _now_z(1)}),
        encoding="utf-8")
    (d / "timeline.jsonl").write_text(
        "".join(json.dumps({"at": f"2026-11-27T0{i}:00:00Z", "state": s}) + "\n" for i, s in enumerate(timeline)),
        encoding="utf-8")
    return d


def test_archive_dir_is_sibling_of_jobs_and_env_wins(tmp_path, monkeypatch):
    assert claude_run.jobs_archive_dir() == str(tmp_path / "jobs-archive")
    monkeypatch.setenv("WATCHDOG_CLAUDE_JOBS_ARCHIVE", str(tmp_path / "elsewhere"))
    assert claude_run.jobs_archive_dir() == str(tmp_path / "elsewhere")


def test_job_path_prefers_jobs_then_archive_then_jobs(tmp_path):
    jobs, arch = tmp_path / "jobs", tmp_path / "jobs-archive"
    # 둘 다 없다 — 옮기기 전과 같은 jobs 쪽 경로(「없음」 갈래 그대로)
    assert claude_run.job_path(ID, "state.json") == str(jobs / ID / "state.json")
    _job(arch)
    assert claude_run.job_path(ID, "state.json") == str(arch / ID / "state.json")
    _job(jobs)
    assert claude_run.job_path(ID, "state.json") == str(jobs / ID / "state.json"), "jobs/ 가 이긴다"


def test_job_path_rejects_bad_id_and_name(tmp_path):
    _job(tmp_path / "jobs-archive")
    for bad in ("", None, "../jobs", "ABCD1234", "abcd123", "abcd12345", "abcd1234/..", "abcd1234\n"):
        assert claude_run.job_path(bad, "state.json") is None, bad
    for bad in ("", ".", "..", "../x", "a/b"):
        assert claude_run.job_path(ID, bad) is None, bad


def test_archived_job_is_read_by_every_reader(tmp_path):
    _job(tmp_path / "jobs-archive", name="#7 보관된 세션", state="stopped", timeline=("working", "blocked"))
    meta = claude_run.session_meta(ID)
    assert meta and meta["name"] == "#7 보관된 세션" and meta["sid"] == "s-" + ID
    assert sessionlist.job_state(ID)["state"] == "stopped"
    assert sessionlist.timeline_last(ID) == ("2026-11-27T01:00:00Z", "blocked")
    assert sessionwake.job_state(ID)["state"] == "stopped"
    assert relay.load_job_state(ID, jobs_dir=str(tmp_path / "jobs"),
                                archive_dir=str(tmp_path / "jobs-archive"))["name"] == "#7 보관된 세션"


def test_jobs_copy_wins_over_archive(tmp_path):
    _job(tmp_path / "jobs-archive", name="옛 사본", state="stopped", timeline=("blocked",))
    _job(tmp_path / "jobs", name="지금", state="working", timeline=("working",))
    assert claude_run.session_meta(ID)["name"] == "지금"
    assert sessionlist.job_state(ID)["state"] == "working"
    assert sessionlist.timeline_last(ID)[1] == "working"
    assert sessionwake.job_state(ID)["state"] == "working"
    assert relay.load_job_state(ID, jobs_dir=str(tmp_path / "jobs"),
                                archive_dir=str(tmp_path / "jobs-archive"))["name"] == "지금"


def test_missing_in_both_is_unchanged(tmp_path):
    assert claude_run.session_meta(ID) is None
    assert sessionlist.job_state(ID) is None
    assert sessionlist.timeline_last(ID) == ("", "")
    assert sessionwake.job_state(ID) is None
    assert relay.load_job_state(ID, jobs_dir=str(tmp_path / "jobs"), archive_dir=str(tmp_path / "jobs-archive")) is None


def test_broken_state_in_archive_is_broken_not_missing(tmp_path):
    d = tmp_path / "jobs-archive" / ID
    d.mkdir(parents=True)
    (d / "state.json").write_text("{깨짐", encoding="utf-8")
    assert sessionlist.job_state(ID) == sessionlist.JOB_BROKEN


def test_bad_id_never_escapes(tmp_path):
    # 보관 자리 바깥에 state.json 을 둬도 짜 맞춘 id 로 못 읽는다
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "state.json").write_text(json.dumps({"state": "done", "updatedAt": _now_z()}))
    (tmp_path / "x" / "timeline.jsonl").write_text(json.dumps({"at": "z", "state": "done"}) + "\n")
    for bad in ("../x", "../../x"):
        assert sessionlist.job_state(bad) is None
        assert sessionlist.timeline_last(bad) == ("", "")
        assert sessionwake.job_state(bad) is None
        assert claude_run.session_meta(bad) is None
    (tmp_path / "jobs").mkdir()
    assert relay.load_job_state("../x", jobs_dir=str(tmp_path / "jobs"),
                                archive_dir=str(tmp_path / "jobs-archive")) is None


def test_rename_and_strip_follow_archive_only_without_explicit_dir(tmp_path):
    arch = _job(tmp_path / "jobs-archive", name="세션")
    assert claude_run.rename_session(ID, 12) is True
    assert json.loads((arch / "state.json").read_text())["name"] == "#12 세션"
    assert claude_run.strip_issue_tag(ID) is True
    assert json.loads((arch / "state.json").read_text())["name"] == "세션"
    # jobs_dir 를 준 부름은 그 폴더만 본다 — 보관 자리로 새지 않는다
    other = tmp_path / "other"
    other.mkdir()
    assert claude_run.rename_session(ID, 12, jobs_dir=str(other)) is False
    assert json.loads((arch / "state.json").read_text())["name"] == "세션"


def test_relay_default_dirs_fall_back_to_archive(tmp_path, monkeypatch):
    jobs, arch = tmp_path / "rjobs", tmp_path / "rjobs-archive"
    jobs.mkdir()
    _job(arch, name="보관")
    monkeypatch.setattr(relay, "JOBS_DIR", str(jobs))
    monkeypatch.setattr(relay, "JOBS_ARCHIVE_DIR", str(arch))
    assert relay.load_job_state(ID)["name"] == "보관"
    # 잡 폴더를 따로 준 부름은 보관 자리를 안 본다(옛 계약)
    assert relay.load_job_state(ID, jobs_dir=str(jobs)) is None


def _fresh_relay(name):
    spec = importlib.util.spec_from_file_location(name, os.path.join(WD, "claude-plugin", "lib", "relay.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_relay_archive_dir_follows_claude_config_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))
    mod = _fresh_relay("plugin_relay_cfg")
    assert (mod.JOBS_DIR, mod.JOBS_ARCHIVE_DIR) == (str(tmp_path / "cfg" / "jobs"), str(tmp_path / "cfg" / "jobs-archive"))
    # 기본 자리로 부르면 그 계정 문맥의 보관 자리까지 본다
    _job(tmp_path / "cfg" / "jobs-archive", name="계정 보관")
    assert mod.load_job_state(ID)["name"] == "계정 보관"
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    mod = _fresh_relay("plugin_relay_nocfg")
    assert mod.JOBS_ARCHIVE_DIR == os.path.expanduser("~/.claude/jobs-archive")
