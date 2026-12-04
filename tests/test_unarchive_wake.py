"""보관 자리로 옮긴 끝난 세션을 깨우는 길(이슈 #2134 리뷰 Important 1) — 깨우기 앞에서 `jobs/` 로 되돌리는지.

`claude agents --json --all`·`claude --bg --resume` 은 `jobs/` 만 본다. 가짜 하네스(`_harness_all`)도 그렇게 —
`jobs/<id8>` 폴더가 있을 때만 그 세션 행을 낸다. 두 상태를 다 잰다: (a) 보관 자리에 있다 → 되돌린 뒤 깨우기가 예전처럼
간다 (b) 이미 `jobs/` 에 있다 → 옮기기 없이 예전과 같은 호출. 잡 폴더·보관 자리는 conftest 가 tmp_path 로 돌린다.
"""
import json
import os
import subprocess

import claude_run
import codesend
import console
import coord
import dispatch
import sessionchat
import sessionctl

ID = "abcd1234"
SID = ID + "-0000-4000-8000-000000000001"


def _job(root, id8=ID):
    d = root / id8
    d.mkdir(parents=True)
    (d / "state.json").write_text(json.dumps({"state": "done", "sessionId": SID}), encoding="utf-8")
    return d


def _harness_all(cwd, calls):
    """`claude agents --json --all` 대역 — 부를 때 `jobs/` 에 폴더가 있는 세션만 낸다."""
    def agents_all():
        calls.append(os.path.isdir(os.path.join(claude_run.jobs_dir(), ID)))
        return [{"id": ID, "sid": SID, "cwd": str(cwd), "pid": ""}] if calls[-1] else []
    return agents_all


def _where(tmp_path):
    return tmp_path / "jobs" / ID, tmp_path / "jobs-archive" / ID


# --- claude_run.unarchive ---------------------------------------------------

def test_unarchive_states(tmp_path):
    live, arch = _where(tmp_path)
    assert claude_run.unarchive(ID) is False                 # 둘 다 없다
    _job(tmp_path / "jobs-archive")
    os.utime(arch, (1, 1))
    assert claude_run.unarchive(ID) is True and live.is_dir() and not arch.exists()
    assert abs(os.stat(live).st_mtime - __import__("time").time()) < 60, "되돌린 폴더는 지금 시각을 찍는다"
    assert claude_run.unarchive(ID) is True                  # 이미 jobs/ 에 있다
    _job(tmp_path / "jobs-archive")                          # 둘 다 있으면 손대지 않는다
    assert claude_run.unarchive(ID) is True and arch.is_dir()


def test_unarchive_rejects_bad_ids(tmp_path):
    (tmp_path / "jobs-archive" / "x").mkdir(parents=True)
    for bad in ("", None, "../x", "zz../..", "ABCD1234", "abcd123"):
        assert claude_run.unarchive(bad) is False
    assert not (tmp_path / "jobs").exists()


def test_unarchive_swallows_rename_failure(tmp_path, monkeypatch):
    _job(tmp_path / "jobs-archive")

    def boom(a, b):
        raise OSError("EXDEV")
    monkeypatch.setattr(claude_run.os, "rename", boom)
    assert claude_run.unarchive(ID) is False


def _git(*a, cwd=None):
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    return subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True, env=env).stdout


def _snapshot_job(tmp_path):
    """jobs/ 의 잡 + tmp 안 detached 스냅샷 워크트리(리뷰 스냅샷 꼴)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "-q", "-b", "main", cwd=repo)
    (repo / "f").write_text("1")
    _git("add", "f", cwd=repo)
    _git("commit", "-qm", "c", cwd=repo)
    _job(tmp_path / "jobs")
    snap = tmp_path / "jobs" / ID / "tmp" / "snap"
    _git("worktree", "add", "-q", "--detach", str(snap), "HEAD", cwd=repo)
    return repo


def _wt(repo):
    """`git worktree list --porcelain` → {경로: prunable 인가}."""
    out, cur = {}, None
    for ln in _git("worktree", "list", "--porcelain", cwd=repo).splitlines():
        if ln.startswith("worktree "):
            cur = ln.split(" ", 1)[1]
            out[cur] = False
        elif ln.startswith("prunable") and cur:
            out[cur] = True
    return out


def test_unarchive_repairs_snapshot_registration_so_prune_keeps_it(tmp_path):
    repo = _snapshot_job(tmp_path)
    live, arch = _where(tmp_path)
    arch.parent.mkdir()
    os.rename(live, arch)                                     # 옮기는 배치와 같은 꼴: rename + 지금 자리 고치기
    assert claude_run.repair_job_worktrees(str(arch)) == 1
    assert _wt(repo)[str(arch / "tmp" / "snap")] is False
    assert claude_run.unarchive(ID) is True
    snap = live / "tmp" / "snap"
    assert _wt(repo).get(str(snap)) is False, "되돌린 자리를 가리키고 prunable 이 아니다"
    assert str(arch / "tmp" / "snap") not in _wt(repo)
    _git("worktree", "prune", cwd=repo)                       # 머지 워커·원격 보기가 도는 정리
    assert str(snap) in _wt(repo)
    _git("status", "--short", cwd=snap)                       # 「not a git repository」 가 아니다


def test_unarchive_of_a_job_already_in_jobs_runs_no_repair(tmp_path, monkeypatch):
    repo = _snapshot_job(tmp_path)
    before = _wt(repo)
    calls = []
    monkeypatch.setattr(claude_run, "repair_job_worktrees", lambda *a, **k: calls.append(a) or 0)
    assert claude_run.unarchive(ID) is True
    assert calls == [] and _wt(repo) == before


def test_unarchive_survives_a_repair_crash(tmp_path, monkeypatch):
    _job(tmp_path / "jobs-archive")

    def boom(*a, **k):
        raise RuntimeError("git 없음")
    monkeypatch.setattr(claude_run, "repair_job_worktrees", boom)
    assert claude_run.unarchive(ID) is True and (tmp_path / "jobs" / ID).is_dir()


def test_repair_of_a_missing_folder_does_nothing(tmp_path):
    calls = []
    assert claude_run.repair_job_worktrees(str(tmp_path / "gone"), run=lambda *a, **k: calls.append(a)) == 0
    assert calls == []


def test_unarchive_never_replaces_a_non_folder_in_jobs(tmp_path):
    _job(tmp_path / "jobs-archive")
    (tmp_path / "jobs").mkdir()
    os.symlink(str(tmp_path / "nowhere"), str(tmp_path / "jobs" / ID))      # 끊긴 링크 — isdir 는 거짓, 자리는 찼다
    assert claude_run.unarchive(ID) is False
    assert (tmp_path / "jobs-archive" / ID / "state.json").is_file()


def test_archived_ids_unreadable_is_none(tmp_path, monkeypatch):
    (tmp_path / "afile").write_text("x")
    monkeypatch.setenv("WATCHDOG_CLAUDE_JOBS_ARCHIVE", str(tmp_path / "afile"))
    assert claude_run.archived_ids() is None


def test_archived_ids(tmp_path):
    assert claude_run.archived_ids() == set()
    _job(tmp_path / "jobs-archive")
    (tmp_path / "jobs-archive" / "notes").mkdir()
    assert claude_run.archived_ids() == {ID}


# --- coord.slot_state -------------------------------------------------------

def test_coord_slot_state_restores_an_archived_coordinator(tmp_path):
    live, arch = _where(tmp_path)
    _job(tmp_path / "jobs-archive")
    calls = []
    state, row = coord.slot_state({"bg_id": ID, "sid": SID}, registry=lambda: [],
                                  agents_all=_harness_all(tmp_path, calls))
    assert (state, row["sid"]) == ("stopped", SID), "「사라짐」이 아니라 깨울 수 있는 멈춘 조정자다"
    assert calls == [True] and live.is_dir() and not arch.exists()


def test_coord_slot_state_in_jobs_is_unchanged(tmp_path):
    live, arch = _where(tmp_path)
    _job(tmp_path / "jobs")
    before = os.stat(live).st_mtime_ns
    calls = []
    state, row = coord.slot_state({"bg_id": ID, "sid": SID}, registry=lambda: [],
                                  agents_all=_harness_all(tmp_path, calls))
    assert (state, row["sid"], calls) == ("stopped", SID, [True])
    assert os.stat(live).st_mtime_ns == before and not arch.exists()


def test_coord_slot_state_missing_everywhere_is_still_gone(tmp_path):
    calls = []
    state, why = coord.slot_state({"bg_id": ID, "sid": SID}, registry=lambda: [],
                                  agents_all=_harness_all(tmp_path, calls))
    assert (state, calls) == ("gone", [False]) and "agents --all" in why


def test_coord_live_slot_does_not_touch_the_archive(tmp_path):
    _job(tmp_path / "jobs-archive")
    state, _r = coord.slot_state({"bg_id": ID, "sid": SID},
                                 registry=lambda: [{"bg": ID, "sid": SID}], agents_all=lambda: 1 / 0)
    assert state == "live" and (tmp_path / "jobs-archive" / ID).is_dir()


# --- sessionchat._resolve (세션 대화 이어 깨우기) -----------------------------

def _resolve(tmp_path, calls):
    every = _harness_all(tmp_path, calls)
    return sessionchat._resolve(SID, lambda s: None, os.path.exists, lambda: (every(), ""))


def test_sessionchat_resolve_restores_then_resumes(tmp_path):
    live, arch = _where(tmp_path)
    _job(tmp_path / "jobs-archive")
    calls = []
    assert _resolve(tmp_path, calls) == ("resume", str(tmp_path))
    assert calls == [True] and live.is_dir() and not arch.exists()


def test_sessionchat_resolve_in_jobs_is_unchanged(tmp_path):
    live, _arch = _where(tmp_path)
    _job(tmp_path / "jobs")
    before = os.stat(live).st_mtime_ns
    calls = []
    assert _resolve(tmp_path, calls) == ("resume", str(tmp_path)) and calls == [True]
    assert os.stat(live).st_mtime_ns == before


def test_sessionchat_resolve_missing_is_still_409(tmp_path):
    calls = []
    mode, (code, _obj) = _resolve(tmp_path, calls)
    assert (mode, code, calls) == (None, 409, [False])


# --- /code 이어 띄우기(console.code_inbox_send → codesend.send) --------------

def _code_send(tmp_path, monkeypatch, calls):
    seen = {}
    monkeypatch.setattr(dispatch, "agents_all", _harness_all(tmp_path, calls))
    monkeypatch.setattr(console, "_agent_rows", lambda: [])
    monkeypatch.setattr(codesend, "clean", lambda obj: obj)

    def send(p, **kw):
        seen["row"] = codesend._resolve_resume_row(p["target"], kw["agents_all"])
        return 200, {"ok": True}
    monkeypatch.setattr(codesend, "send", send)
    monkeypatch.setattr(console, "invalidate_agents", lambda: None)
    target = {"mode": "resume", "bg": ID, "sid": "", "issue": None}
    code, _obj = console.code_inbox_send(json.dumps({"target": target}))
    return code, seen.get("row")


def test_code_resume_restores_an_archived_session(tmp_path, monkeypatch):
    live, arch = _where(tmp_path)
    _job(tmp_path / "jobs-archive")
    calls = []
    code, row = _code_send(tmp_path, monkeypatch, calls)
    assert code == 200 and row and row["sid"] == SID and calls == [True]
    assert live.is_dir() and not arch.exists()


def test_code_resume_in_jobs_is_unchanged(tmp_path, monkeypatch):
    live, _arch = _where(tmp_path)
    _job(tmp_path / "jobs")
    before = os.stat(live).st_mtime_ns
    calls = []
    code, row = _code_send(tmp_path, monkeypatch, calls)
    assert code == 200 and row["sid"] == SID and calls == [True]
    assert os.stat(live).st_mtime_ns == before


def test_unarchive_target_falls_back_to_sid(tmp_path):
    _job(tmp_path / "jobs-archive")
    assert codesend.unarchive_target({"bg": "", "sid": SID}) is True
    assert (tmp_path / "jobs" / ID).is_dir()


# --- /code 받는 쪽 목록(console.code_inbox_targets) — 보관 자리의 끝난 세션도 후보로 -----------------

def _archived_job(root, id8, sid, cwd, name="옛 세션", created="2026-11-20T01:00:00.000Z"):
    d = root / id8
    d.mkdir(parents=True)
    (d / "state.json").write_text(json.dumps({"state": "done", "sessionId": sid, "cwd": str(cwd), "name": name,
                                              "createdAt": created, "updatedAt": created}), encoding="utf-8")
    return d


def _targets(tmp_path, monkeypatch, wt, all_rows, where=None):
    import codeinbox
    import codeview
    monkeypatch.setattr(codeview, "resolve_ref", lambda repo, ref: ({"path": str(wt)}, "sha"))
    monkeypatch.setattr(codeview, "_branch_map", lambda path: {"feat": [str(wt)]})
    monkeypatch.setattr(codeview, "_worktree_map", lambda path: {"feat": [str(wt)]})
    monkeypatch.setattr(console, "_agent_rows", lambda: [])
    monkeypatch.setattr(dispatch, "agents_all", lambda: list(all_rows))
    monkeypatch.setattr(codeinbox, "where_all", lambda: dict(where or {}))
    code, obj = console.code_inbox_targets({"repo": ["edge"], "ref": ["feat"]})
    assert code == 200
    return obj


def _where_now(sid, cwd):
    import time
    return {sid: {"cwd": str(cwd), "at": time.strftime("%Y-%m-%dT%H:%M:%S")}}


def test_code_targets_offer_an_archived_ended_session(tmp_path, monkeypatch):
    wt = tmp_path / "wt"
    wt.mkdir()
    _archived_job(tmp_path / "jobs-archive", ID, SID, wt)
    _archived_job(tmp_path / "jobs-archive", "bbbb0001", "bbbb0001-0000-4000-8000-000000000009", tmp_path)  # 남의 폴더
    obj = _targets(tmp_path, monkeypatch, wt, [], where=_where_now(SID, wt))
    rows = obj["rows"]
    assert [(r["sid"], r["bg"], r["mode"]) for r in rows] == [(SID, ID, "resume")], "where 행이 session 으로 안 되살아난다"
    assert rows[0]["name"] == "옛 세션" + codesend._STOPPED_SUFFIX and obj["agents_ok"] is True


def test_code_targets_with_only_jobs_sessions_are_unchanged(tmp_path, monkeypatch):
    wt = tmp_path / "wt"
    wt.mkdir()
    all_rows = [{"id": ID, "sid": SID, "name": "지금 세션", "cwd": str(wt), "pid": "", "startedAt": "1"}]
    with_empty = _targets(tmp_path, monkeypatch, wt, all_rows)
    (tmp_path / "jobs-archive").mkdir()                      # 보관 자리가 비었어도 같다
    assert _targets(tmp_path, monkeypatch, wt, all_rows) == with_empty
    monkeypatch.setattr(claude_run, "archived_agent_rows", lambda: [])   # 덧붙이기 없는 옛 꼴과 같다
    assert _targets(tmp_path, monkeypatch, wt, all_rows) == with_empty
    assert [(r["sid"], r["mode"]) for r in with_empty["rows"]] == [(SID, "resume")]


def test_code_targets_keep_agents_ok_false_when_all_query_failed(tmp_path, monkeypatch):
    wt = tmp_path / "wt"
    wt.mkdir()
    _archived_job(tmp_path / "jobs-archive", ID, SID, wt)
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: (None, "ssh 실패"))
    obj = _targets(tmp_path, monkeypatch, wt, [])
    assert obj["agents_ok"] is False and obj["rows"] == []


def test_archived_agent_rows_shape_skip_and_cache(tmp_path):
    _archived_job(tmp_path / "jobs-archive", ID, SID, tmp_path)
    (tmp_path / "jobs-archive" / "bbbb0002").mkdir()        # state.json 없음 — 건너뛴다
    rows = claude_run.archived_agent_rows()
    assert rows == [{"id": ID, "sid": SID, "name": "옛 세션", "kind": "background", "cwd": str(tmp_path),
                     "state": "done", "status": "", "pid": "", "startedAt": "1795136400000"}]
    # 같은 mtime 이면 다시 안 읽는다 — 파일을 바꿔도 캐시 값
    (tmp_path / "jobs-archive" / ID / "state.json").write_text("{깨짐")
    assert claude_run.archived_agent_rows() == rows
    # jobs/ 에도 있으면 뺀다(그쪽이 이긴다)
    (tmp_path / "jobs" / ID).mkdir(parents=True)
    assert claude_run.archived_agent_rows() == []


def test_archived_agent_rows_refresh_when_a_job_moves_in(tmp_path):
    arch = tmp_path / "jobs-archive"
    _archived_job(arch, ID, SID, tmp_path)
    assert [r["id"] for r in claude_run.archived_agent_rows()] == [ID]
    _archived_job(arch, "cccc0001", "cccc0001-0000-4000-8000-000000000001", tmp_path)
    t = os.stat(arch).st_mtime_ns + 10 ** 9                  # 같은 초 안 두 번 쓰기에도 키가 바뀌게
    os.utime(arch, ns=(t, t))
    assert sorted(r["id"] for r in claude_run.archived_agent_rows()) == [ID, "cccc0001"]


# --- dispatch._resume_now(이어 띄우기의 마지막 길목) --------------------------

class _P:
    def __init__(self, out):
        self.returncode, self.stdout, self.stderr = 0, out, ""


def _resume_now(tmp_path, monkeypatch):
    seen = []

    def run(argv, **kw):
        seen.append(os.path.isdir(os.path.join(claude_run.jobs_dir(), ID)))
        return _P(f"resumed · {ID} · x")
    monkeypatch.setattr(dispatch.subprocess, "run", run)
    monkeypatch.setattr(claude_run, "parse_woke_id", lambda out: ID)
    return dispatch._resume_now(SID, "글", str(tmp_path)), seen


def test_resume_now_restores_before_the_cli(tmp_path, monkeypatch):
    live, arch = _where(tmp_path)
    _job(tmp_path / "jobs-archive")
    (ok, *_r), seen = _resume_now(tmp_path, monkeypatch)
    assert ok is True and seen == [True], "`--resume` 이 돌 때 jobs/<id8> 가 이미 있다"
    assert live.is_dir() and not arch.exists()


def test_resume_now_in_jobs_is_unchanged(tmp_path, monkeypatch):
    live, _arch = _where(tmp_path)
    _job(tmp_path / "jobs")
    before = os.stat(live).st_mtime_ns
    (ok, *_r), seen = _resume_now(tmp_path, monkeypatch)
    assert ok is True and seen == [True] and os.stat(live).st_mtime_ns == before


# --- 세션 정리의 멈춤 표식 쓸기 ------------------------------------------------

def test_session_ctl_sweep_keeps_marks_of_archived_sessions(tmp_path, monkeypatch):
    _job(tmp_path / "jobs-archive")
    gone = "eeee0000-0000-4000-8000-000000000002"
    for sid in (SID, gone):
        os.makedirs(os.path.join(sessionctl.root(), sid))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    console._sweep_session_ctl()
    assert sorted(os.listdir(sessionctl.root())) == [SID], "보관 자리 세션의 표식은 남고 정말 없는 세션 것만 쓸린다"


def test_session_ctl_sweep_skips_when_archive_unreadable(tmp_path, monkeypatch):
    gone = "eeee0000-0000-4000-8000-000000000003"
    os.makedirs(os.path.join(sessionctl.root(), gone))
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    monkeypatch.setattr(claude_run, "archived_ids", lambda: None)
    console._sweep_session_ctl()
    assert os.listdir(sessionctl.root()) == [gone]


def test_session_ctl_sweep_unions_archive_reads_around_the_all_query(tmp_path, monkeypatch):
    moved = "eeee0000-0000-4000-8000-000000000004"          # `--all` 을 읽는 사이 jobs → 보관 자리로 옮겨졌다
    gone = "dddd0000-0000-4000-8000-000000000005"
    for sid in (moved, gone):
        os.makedirs(os.path.join(sessionctl.root(), sid))
    reads = iter([set(), {"eeee0000"}])
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    monkeypatch.setattr(claude_run, "archived_ids", lambda: next(reads))
    console._sweep_session_ctl()
    assert os.listdir(sessionctl.root()) == [moved]
    reads = iter([{"eeee0000"}, None])                        # 뒤 읽기가 실패하면 쓸지 않는다
    monkeypatch.setattr(claude_run, "archived_ids", lambda: next(reads))
    os.makedirs(os.path.join(sessionctl.root(), gone))
    console._sweep_session_ctl()
    assert sorted(os.listdir(sessionctl.root())) == sorted([moved, gone])
