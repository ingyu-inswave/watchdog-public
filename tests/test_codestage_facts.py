"""끝남 뒤 단계 재료(이슈 #2415 작업 2) — `codestage_facts` 를 임시 git 저장소·임시 tracker DB 로 잰다.

저장소는 `config.MERGE_REPOS` 를 가짜 사전으로 바꿔 세우고(`tests/helpers.py` `FAKE_MERGE_REPOS` 꼴), 조각 자리는
`plugin_registry.FRAGMENTS` 를 비운 뒤 가짜 조각만 꽂는다. 배포 락 탐침(`merge_worker.deploy_running`)은 가짜로 바꾼다
— 라이브 락 파일을 건드리지 않는다."""
import datetime as dt
import json
import subprocess

import pytest

import codestage
import codestage_facts as cf
import config
import deploymark
import merge_worker
import plugin_registry
import tracker

NOW = dt.datetime(2026, 12, 5, 21, 18)
ISO = "%Y-%m-%dT%H:%M:%S"


def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


def _repo(path, base="main", n=4):
    path.mkdir()
    _sh(path, "init", "-b", base)
    _sh(path, "config", "user.email", "t@t")
    _sh(path, "config", "user.name", "t")
    shas = []
    for i in range(n):
        (path / "f.txt").write_text(f"{i}\n")
        _sh(path, "add", ".")
        _sh(path, "commit", "-m", f"c{i}")
        shas.append(_sh(path, "rev-parse", "HEAD"))
    return str(path), shas


def _origin(path, base, *shas):
    for s in shas:
        _sh(path, "update-ref", "-m", "update by push", f"refs/remotes/origin/{base}", s)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    deploymark.reset_for_tests()
    monkeypatch.setattr(plugin_registry, "FRAGMENTS", {s: [] for s in plugin_registry.FRAGMENT_SLOTS})
    monkeypatch.setattr(merge_worker, "deploy_running", lambda: False)
    monkeypatch.setattr(config, "DEPLOY_DIR", str(tmp_path / "deploy"))
    yield
    deploymark.reset_for_tests()


@pytest.fixture()
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _repos(monkeypatch, **specs):
    monkeypatch.setattr(config, "MERGE_REPOS", dict(specs))


def _wd_spec(path):
    return {"label": "관제소", "path": path, "base": "main", "gate": ["bin/claude-test"],
            "deploy": {"cmd": ["bin/deploy-console"]}, "push": {"how": "direct"}}


def _claude_spec(path):
    return {"label": "claude-home", "path": path, "base": "main", "gate": ["x"], "push": {"how": "direct"}}


def _edge_spec(path):
    return {"label": "EdgeSquare", "path": path, "base": "develop", "gate": ["x"],
            "push": {"how": "batch", "job": "edge-push", "window": True}}


def _issue(conn, title="이슈"):
    return tracker.create(conn, title, size="S")


def _mr(conn, iid, repo, state, sha="", *, rid=None, updated="2026-12-05T21:00:00", branch="b", base="main"):
    detail = f"{sha[:9]} 머지" if state == "merged" and sha else ""
    cols = "issue_id, repo, branch, base, state, detail, created, updated"
    vals = [iid, repo, branch, base, state, detail, updated, updated]
    if rid is not None:
        cols, vals = "id, " + cols, [rid] + vals
    cur = conn.execute(f"INSERT INTO merge_request ({cols}) VALUES ({','.join('?' * len(vals))})", vals)
    conn.commit()
    return tracker.merge_req(conn, cur.lastrowid)


def _mark(tmp_path, sha, at="2026-12-05T21:08:16+09:00"):
    d = tmp_path / "deploy"
    d.mkdir(exist_ok=True)
    (d / "DEPLOYED_FROM").write_text(json.dumps({"sha": sha, "at": at, "dirty": False}), encoding="utf-8")


# ── 배포 저장소 ──

def test_gather_deploy_repo_landed_and_pre(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "wd")
    _repos(monkeypatch, wd=_wd_spec(path))
    _mark(tmp_path, c2)
    a, b = _issue(conn), _issue(conn)
    r1 = _mr(conn, a, "wd", "merged", c1, updated="2026-12-05T20:00:00")
    r2 = _mr(conn, b, "wd", "merged", c3, updated="2026-12-05T21:10:00")
    tracker.add_log(conn, a, "[배포] wd — rc=0 · 배포 완료", at="2026-12-05T20:00:09")
    rf = cf.gather(conn, [r1, r2], NOW)["wd"]
    assert rf["err"] == ""
    assert rf["steps"] == ("머지 게이트", "배포", "배포 확인")
    assert rf["landed"] == {c1[:9]: "2026-12-05T20:00:09"}
    assert rf["pre"] == frozenset({c3[:9]})
    assert rf["deploy"]["running"] is False and rf["deploy"]["pending"] is False
    it = codestage.judge(r2, rf, NOW)
    assert (it["k"], it["word"]) == ("wait", "배포 전")


def test_gather_deploy_landed_time_without_log_line_is_empty(conn, monkeypatch, tmp_path):
    """리뷰 반영 6 — 배포 표의 `at` 은 마지막 배포 시각이지 그 머지가 놓인 시각이 아니다. `[배포] … rc=0` 줄이 없으면 시각을
    비운다(「관제소 배포」, 시각 없이)."""
    path, (c0, c1, c2, c3) = _repo(tmp_path / "wd")
    _repos(monkeypatch, wd=_wd_spec(path))
    _mark(tmp_path, c2, at="2026-12-05T21:08:16")
    r1 = _mr(conn, _issue(conn), "wd", "merged", c1, updated="2026-12-05T20:00:00")
    rf = cf.gather(conn, [r1], NOW)["wd"]
    assert rf["landed"] == {c1[:9]: ""}
    it = codestage.judge(r1, rf, NOW)
    assert (it["k"], it["word"], it["det"]) == ("ok", "쓸 수 있음", "관제소 배포")


def test_gather_deploy_fail_lines_are_read(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "wd")
    _repos(monkeypatch, wd=_wd_spec(path))
    _mark(tmp_path, c2)
    a = _issue(conn)
    r = _mr(conn, a, "wd", "merged", c3, updated="2026-12-05T21:10:00")
    tracker.add_log(conn, a, "[배포 실패] wd — rc=1 · 드리프트", at="2026-12-05T21:10:30")
    tracker.add_log(conn, a, "다른 줄", at="2026-12-05T21:10:40")
    rf = cf.gather(conn, [r], NOW)["wd"]
    assert rf["deploy"]["logs"] == {a: [("2026-12-05T21:10:30", "[배포 실패] wd — rc=1 · 드리프트")]}
    assert codestage.judge(r, rf, NOW)["word"] == "배포 실패"


def test_gather_rolled_back_merge_until_a_later_deploy_carries_it(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "wd")
    _repos(monkeypatch, wd=_wd_spec(path))
    _mark(tmp_path, c1)
    (tmp_path / "deploy" / "DEPLOYED_FROM.pending").write_text("")
    (tmp_path / "deploy.bad").mkdir()
    a, b = _issue(conn), _issue(conn)
    r = _mr(conn, a, "wd", "merged", c2, updated="2026-12-05T21:10:00")
    _mr(conn, b, "wd", "merged", c3, updated="2026-12-05T21:15:00", branch="b2")
    tracker.add_log(conn, a, "[배포 되돌림] wd — rc=5 · 되돌림: / — 직전 배포로 돌려놓았다", at="2026-12-05T21:10:30")
    st = cf.for_issues(conn, [a], NOW)[a]
    assert (st["k"], st["word"], st["det"]) == ("fail", "되돌림", "관제소 상주 콘솔은 앞 배포다")
    assert cf.for_issues(conn, [b], NOW)[b]["word"] == "배포 전"
    (tmp_path / "deploy.bad").rmdir()
    assert cf.for_issues(conn, [a], NOW)[a]["word"] == "배포 확인 실패"
    _mark(tmp_path, c3)
    (tmp_path / "deploy" / "DEPLOYED_FROM.pending").unlink()
    assert codestage.judge(r, cf.gather(conn, [r], NOW)["wd"], NOW)["word"] == "쓸 수 있음"


# ── push 저장소 ──

def test_gather_push_repo_uses_local_origin_ref_without_fetch(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "ch")
    _repos(monkeypatch, claude=_claude_spec(path))
    now = dt.datetime.now().replace(microsecond=0)
    before = (now - dt.timedelta(minutes=5)).strftime(ISO)
    r1 = _mr(conn, _issue(conn), "claude", "merged", c1, updated=before)
    r3 = _mr(conn, _issue(conn), "claude", "merged", c3, updated=before)
    _origin(path, "main", c0, c2)
    seen = []
    real = subprocess.run

    def spy(argv, *a, **kw):
        seen.append(list(argv))
        return real(argv, *a, **kw)
    monkeypatch.setattr(subprocess, "run", spy)
    rf = cf.gather(conn, [r1, r3], now)["claude"]
    assert not any("fetch" in argv for argv in seen)
    assert rf["err"] == ""
    assert rf["steps"] == ("머지 게이트", "push")
    assert set(rf["landed"]) == {c1[:9]}
    log = deploymark.reflog(path, "origin/main")
    assert rf["landed"][c1[:9]] == log[1][0]            # c0 항목은 c1 을 안 품는다 — 둘째(c2) 항목 시각
    assert rf["pre"] == frozenset({c3[:9]})
    assert codestage.judge(r3, rf, now)["word"] == "push 대기"


def test_no_lane_answer_drops_gate_step(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "edge", base="develop")
    _repos(monkeypatch, edge=_edge_spec(path))
    _origin(path, "develop", c0)
    r = _mr(conn, _issue(conn), "edge", "merged", c2, base="develop")
    rf = cf.gather(conn, [r], NOW)["edge"]
    assert rf["steps"] == ("머지 게이트", "push")
    assert rf["gate"] is None
    it = codestage.judge(r, rf, NOW)
    assert (it["word"], it["det"]) == ("push 대기", "EdgeSquare")


def test_lane_answer_covers_by_ancestor_r5(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "edge", base="develop")
    _repos(monkeypatch, edge=_edge_spec(path))
    _origin(path, "develop", c0)
    e1 = _mr(conn, _issue(conn), "edge", "merged", c2, updated="2026-12-04T17:00:00", base="develop")
    e2 = _mr(conn, _issue(conn), "edge", "merged", c3, updated="2026-12-05T10:00:00", base="develop")
    runs = [{"start": "2026-12-04T11:20:00", "finish": "2026-12-04T12:00:00", "head": c1, "ok": True,
             "failed_lanes": []},
            {"start": "2026-12-04T17:20:00", "finish": "2026-12-04T18:00:00", "head": c2, "ok": False,
             "failed_lanes": ["it-vendor"]},
            {"start": "2026-12-05T11:20:00", "finish": "2026-12-05T12:00:00", "head": c3, "ok": True,
             "failed_lanes": []}]
    lane = {"gate": {"name": "배치 게이트", "runs": runs, "running_since": None, "next": "2026-12-07T06:20:00"},
            "push": {"next": "2026-12-07T07:00:00"}, "repair": {"next": "2026-12-07T08:20:00"}}
    asked = []

    def frag(repo, spec, now):
        asked.append(repo)
        return lane if repo == "edge" else None
    plugin_registry.FRAGMENTS["merge.lane"].append(("fake", frag))
    plugin_registry.FRAGMENTS["merge.lane"].append(("other", lambda repo, spec, now: {"gate": {"name": "딴 게이트"}}))
    marks = []
    real = deploymark.deployed_split

    def spy(p, mark, shas):
        marks.append(mark)
        return real(p, mark, shas)
    monkeypatch.setattr(deploymark, "deployed_split", spy)
    rf = cf.gather(conn, [e1, e2], NOW)["edge"]
    assert rf["steps"] == ("머지 게이트", "배치 게이트", "push")      # 첫 dict 하나만 쓴다
    g = rf["gate"]
    assert g["cover"][c2[:9]]["start"] == "2026-12-04T17:20:00"
    assert g["cover"][c2[:9]]["ok"] is False and g["cover"][c2[:9]]["failed_lanes"] == ["it-vendor"]
    assert g["cover"][c3[:9]]["start"] == "2026-12-05T11:20:00" and g["cover"][c3[:9]]["ok"] is True
    assert c1 not in marks                     # 가장 이른 머지보다 먼저 시작한 회차는 조상 판정을 안 부른다
    assert g["next"] == "2026-12-07T06:20:00" and g["repair_next"] == "2026-12-07T08:20:00"
    assert g["last_start"] == "2026-12-05T11:20:00" and g["running_since"] == ""
    assert rf["push_next"] == "2026-12-07T07:00:00"
    assert codestage.judge(e1, rf, NOW)["word"] == "배치 게이트 실패"
    assert codestage.judge(e2, rf, NOW)["word"] == "push 대기"


def test_lane_times_with_offset_become_local_naive(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "edge", base="develop")
    _repos(monkeypatch, edge=_edge_spec(path))
    _origin(path, "develop", c0)
    local = dt.datetime(2026, 12, 7, 7, 0).astimezone()
    lane = {"gate": {"name": "배치 게이트", "runs": [], "running_since": None, "next": ""},
            "push": {"next": local.isoformat()}}
    plugin_registry.FRAGMENTS["merge.lane"].append(("fake", lambda repo, spec, now: lane))
    rf = cf.gather(conn, [], NOW)["edge"]
    assert rf["push_next"] == "2026-12-07T07:00:00"


# ── 못 잰 저장소(Review Focus 1) ──

def test_unmeasured_repo_is_unknown_not_usable(conn, monkeypatch, tmp_path):
    import merge_queue
    path, (c0, c1, c2, c3) = _repo(tmp_path / "ch")
    _origin(path, "main", c2)
    _repos(monkeypatch, gone=_claude_spec(str(tmp_path / "none")), claude=_claude_spec(path),
           wd=_wd_spec(path))
    rg = _mr(conn, _issue(conn), "gone", "merged", c1)
    rc = _mr(conn, _issue(conn), "claude", "merged", c1)
    rw = _mr(conn, _issue(conn), "wd", "merged", c1)
    facts = cf.gather(conn, [rg, rc, rw], NOW)
    assert facts["gone"]["err"]
    assert facts["gone"]["landed"] == {} and facts["gone"]["pre"] == frozenset()
    assert facts["wd"]["err"] == merge_queue.DEPLOY_ERR_TEXT          # 배포 표 없음
    assert facts["claude"]["err"] == "" and c1[:9] in facts["claude"]["landed"]   # 다른 저장소는 그대로
    assert codestage.judge(rg, facts["gone"], NOW)["k"] == "none"
    assert codestage.judge(rw, facts["wd"], NOW)["word"] == "단계 모름"
    assert codestage.judge(rc, facts["claude"], NOW)["word"] == "쓸 수 있음"


def test_unregistered_repo_key_has_reason(conn, monkeypatch):
    _repos(monkeypatch)
    monkeypatch.setattr(config, "repo_problem", lambda key: "선언이 깨졌다" if key == "x" else "")
    assert cf.gather(conn, [], NOW) == {}
    r = _mr(conn, _issue(conn), "x", "merged", "abcdef1234")
    rf = cf.gather(conn, [r], NOW)["x"]
    assert rf["err"] == "선언이 깨졌다"
    assert codestage.judge(r, rf, NOW)["det"] == "x 선언이 깨졌다"


# ── 이슈·흐름 행·저장소 행 ──

def test_for_issues_handoff_and_meta(conn, monkeypatch):
    _repos(monkeypatch)
    a, b = _issue(conn), _issue(conn)
    for iid in (a, b):
        assert tracker.update(conn, iid, state="done", end_kind="인계")
    tracker.add_log(conn, a, "[인계] 앞 줄 #9 옛 대상")
    tracker.add_log(conn, a, "[인계] #2403 판 2 로 옮김 — 남은 일")
    got = cf.for_issues(conn, [a, b], NOW)
    assert got[a]["word"] == "#2403 으로 넘김"
    assert got[b]["word"] == "다른 이슈로 넘김"
    c = _issue(conn)
    got = cf.for_issues(conn, [c], NOW, flows={c: {"bucket": "me", "layer": "", "live": True}})
    assert (got[c]["k"], got[c]["word"]) == ("run", "도는 중")
    d = _issue(conn)
    assert tracker.update(conn, d, state="done", end_kind="완료")
    assert cf.for_issues(conn, [d], NOW)[d]["word"] == "코드 변경 없음"


def test_for_issues_reads_only_its_own_requests(conn, monkeypatch):
    """상세가 여는 때마다 도는 길이라 머지 요청 표 전체를 읽지 않는다. 한 이슈의 요청 차례는 전체 읽기와 같이 늦은 것부터다."""
    _repos(monkeypatch, wd=_wd_spec("/없는/자리"))
    a, b = _issue(conn), _issue(conn)
    first = _mr(conn, a, "wd", "cancelled", "", branch="b1")
    second = _mr(conn, a, "wd", "waiting", "", branch="b2")
    _mr(conn, b, "wd", "waiting", "", branch="b3")
    seen = {}
    monkeypatch.setattr(codestage, "issue_stage", lambda meta, reqs, *a_, **k: seen.setdefault("ids", [r["id"] for r in reqs]))
    monkeypatch.setattr(tracker, "merge_reqs", lambda *a_, **k: pytest.fail("표 전체를 읽었다"))
    cf.for_issues(conn, [a], NOW)
    assert seen["ids"] == [second["id"], first["id"]]


def test_for_rows_uses_chain_members(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "ch")
    _origin(path, "main", c2)
    _repos(monkeypatch, claude=_claude_spec(path))
    root, child = _issue(conn), _issue(conn)
    _mr(conn, child, "claude", "merged", c1)
    rows = [{"iid": root, "free": False, "state": "done", "layer": "closed", "bucket": "done",
             "member_ids": [root, child], "session": None},
            {"iid": None, "free": True, "member_ids": [], "bucket": "run", "layer": "", "session": {"live": True}}]
    cf.for_rows(conn, rows, NOW)
    assert rows[0]["code"]["word"] == "쓸 수 있음"
    assert rows[0]["code"]["items"][0]["iid"] == child
    assert "code" not in rows[1]


def test_repo_rows_registration_order(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "ch")
    _origin(path, "main", c2)
    _repos(monkeypatch, claude=_claude_spec(path), wd=_wd_spec(str(tmp_path / "none")))
    _mr(conn, _issue(conn), "claude", "merged", c1)
    _mr(conn, _issue(conn), "claude", "failed", branch="z")
    _mr(conn, _issue(conn), "claude", "merged", c3, updated="2026-11-01T10:00:00")     # 7일 밖 — 안 잰다
    run = _mr(conn, _issue(conn), "claude", "running", branch="y")
    rows = cf.repo_rows(conn, NOW)
    assert [r["key"] for r in rows] == ["claude", "wd"]
    assert (rows[0]["k"], rows[0]["word"]) == ("fail", "머지 실패 1")
    assert rows[0]["notyet"] == []
    assert [i["rid"] for i in rows[0]["run"]] == [run["id"]]
    assert rows[0]["det"].endswith(" · 머지 게이트 1")
    assert rows[0]["run"][0]["det"].startswith("claude-home ")




def test_memo_reuses_git_on_second_call(conn, monkeypatch, tmp_path):
    path, (c0, c1, c2, c3) = _repo(tmp_path / "ch")
    _repos(monkeypatch, claude=_claude_spec(path))
    now = dt.datetime.now().replace(microsecond=0)
    r1 = _mr(conn, _issue(conn), "claude", "merged", c1, updated=(now - dt.timedelta(minutes=5)).strftime(ISO))
    r3 = _mr(conn, _issue(conn), "claude", "merged", c3, updated=(now - dt.timedelta(minutes=5)).strftime(ISO))
    _origin(path, "main", c0, c2)
    calls = []
    real = deploymark._git

    def spy(*a, **kw):
        calls.append(a[1])
        return real(*a, **kw)
    monkeypatch.setattr(deploymark, "_git", spy)
    first = cf.gather(conn, [r1, r3], now)
    n_rev, n_ref = calls.count("rev-list"), calls.count("reflog")
    assert n_rev >= 1 and n_ref == 1
    assert cf.gather(conn, [r1, r3], now) == first
    assert calls.count("rev-list") == n_rev and calls.count("reflog") == n_ref


def test_one_rev_parse_per_push_repo_per_gather(conn, monkeypatch, tmp_path):
    """리뷰 반영 3(c) — push 저장소마다 gather 한 번에 rev-parse 한 번(`reflog` 가 ref sha 를 다시 재지 않는다), 차가울 때도
    따뜻할 때도."""
    path, (c0, c1, c2, c3) = _repo(tmp_path / "ch")
    _repos(monkeypatch, claude=_claude_spec(path))
    now = dt.datetime.now().replace(microsecond=0)
    r1 = _mr(conn, _issue(conn), "claude", "merged", c1, updated=(now - dt.timedelta(minutes=5)).strftime(ISO))
    _origin(path, "main", c0, c2)
    calls = []
    real = deploymark._git

    def spy(*a, **kw):
        calls.append(a[1])
        return real(*a, **kw)
    monkeypatch.setattr(deploymark, "_git", spy)
    cf.gather(conn, [r1], now)
    assert calls.count("rev-parse") == 1
    calls.clear()
    cf.gather(conn, [r1], now)
    assert calls == ["rev-parse"]                       # 따뜻하면 ref sha 한 번이 전부


def test_push_times_memo_once_per_window_day_and_not_on_failure(monkeypatch, tmp_path):
    """리뷰 반영 3(a) — push 시각 셈은 (저장소, origin sha, 착지 sha 묶음, 창 시작 날짜)마다 한 번이다(reflog 항목마다 열쇠를
    만들면 기억이 금세 찬다). 못 잰 셈(reflog 를 못 읽음)은 기억하지 않는다."""
    path, (c0, c1, c2, c3) = _repo(tmp_path / "ch")
    _origin(path, "main", c0, c2)
    head = deploymark.ref_sha(path, "origin/main")
    since = "2026-11-28T10:00:00"
    real_reflog = deploymark.reflog
    monkeypatch.setattr(deploymark, "reflog", lambda *a, **k: [])
    assert cf._push_times(path, "origin/main", head, {c1[:9]: "2026-11-29T00:00:00"}, since) == {c1[:9]: ""}
    monkeypatch.setattr(deploymark, "reflog", real_reflog)
    first = cf._push_times(path, "origin/main", head, {c1[:9]: "2026-11-29T00:00:00"}, since)
    assert first[c1[:9]] != ""                          # 실패를 기억했다면 "" 가 눌어붙는다
    n = len(deploymark._MEMO)

    def boom(*a, **k):
        raise AssertionError("기억한 셈이 다시 git 을 쳤다")
    monkeypatch.setattr(deploymark, "reflog", boom)
    monkeypatch.setattr(deploymark, "deployed_split", boom)
    assert cf._push_times(path, "origin/main", head, {c1[:9]: "2026-11-29T00:00:00"}, "2026-11-28T15:30:00") == first
    assert len(deploymark._MEMO) == n


def test_for_issues_gathers_only_requested_repos(conn, monkeypatch, tmp_path):
    """리뷰 반영 3(d) — 이슈·흐름 행·전에 끝남은 요청이 있는 저장소만 잰다(저장소 행은 등록 저장소 전부)."""
    path, (c0, c1, c2, c3) = _repo(tmp_path / "ch")
    _origin(path, "main", c2)
    _repos(monkeypatch, wd=_wd_spec(str(tmp_path / "none")), claude=_claude_spec(path))
    iid = _issue(conn)
    _mr(conn, iid, "claude", "merged", c1)
    seen = []
    real = cf._repo_facts

    def spy(conn_, key, reqs, now, read):
        seen.append(key)
        return real(conn_, key, reqs, now, read)
    monkeypatch.setattr(cf, "_repo_facts", spy)
    assert cf.for_issues(conn, [iid], NOW)[iid]["word"] == "쓸 수 있음"
    assert seen == ["claude"]
    seen.clear()
    cf.repo_rows(conn, NOW)
    assert seen == ["wd", "claude"]


def test_fragment_slot_registered():
    assert "merge.lane" in plugin_registry.FRAGMENT_SLOTS


def test_log_lines_like(conn):
    a, b = _issue(conn), _issue(conn)
    tracker.add_log(conn, a, "[배포] wd — rc=0 · 끝", at="2026-12-05T10:00:00")
    tracker.add_log(conn, a, "[배포 실패] wd — rc=1 · 실패", at="2026-12-05T11:00:00")
    tracker.add_log(conn, a, "배포 이야기", at="2026-12-05T12:00:00")
    tracker.add_log(conn, b, "[인계] #7", at="2026-12-05T13:00:00")
    got = tracker.log_lines_like(conn, [a, b], ("[배포] ", "[배포 실패] "))
    assert got == {a: [("2026-12-05T10:00:00", "[배포] wd — rc=0 · 끝"),
                       ("2026-12-05T11:00:00", "[배포 실패] wd — rc=1 · 실패")]}
    assert tracker.log_lines_like(conn, [], ("[배포] ",)) == {}
    assert tracker.log_lines_like(conn, [b], ("[인계]",)) == {b: [("2026-12-05T13:00:00", "[인계] #7")]}
    tracker.add_log(conn, b, "100%_달성", at="2026-12-05T14:00:00")
    assert tracker.log_lines_like(conn, [b], ("100%_",)) == {b: [("2026-12-05T14:00:00", "100%_달성")]}
    assert tracker.log_lines_like(conn, [b], ("100%x",)) == {}


# ── 배치 게이트가 시험 줄에서 기다림(이슈 #20631·#2669) ───────────────────────

def _wait_row(conn, repo="edge", caller="batch", *, start=NOW - dt.timedelta(minutes=3), beat=NOW, state=None):
    import pcs
    rid = pcs.run_begin(conn, repo=repo, kind="nightly-full", caller=caller, label="batch-gate develop", sha="a" * 40, issue_id=None,
                        now=start.timestamp())
    conn.execute("UPDATE pc_run SET line=?, came=? WHERE id=?", ('{"tower": true, "remote": true}', start.timestamp(), rid))
    pcs.run_update(conn, rid, now=beat.timestamp(), state=state, **({"pc": "lg"} if state == "running" else {}))
    return rid


def _edge_gate(conn, monkeypatch, tmp_path, *, running=None, gate=True):
    """→ (앞에 끝난 머지를 판정한 것, 뒤에 끝난 머지를 판정한 것, 사실)."""
    path, (c0, c1, c2, _c3) = _repo(tmp_path / "edge", base="develop")
    _repos(monkeypatch, edge=_edge_spec(path))
    _origin(path, "develop", c0)
    at = [(NOW - dt.timedelta(minutes=m)).strftime(cf.ISO) for m in (60, 1)]
    a, b = (_mr(conn, _issue(conn), "edge", "merged", c, updated=t, base="develop") for c, t in zip((c1, c2), at))
    lane = {"push": {"next": "2026-12-07T07:00:00"}}
    if gate:
        lane["gate"] = {"name": "배치 게이트", "runs": [], "running_since": running, "next": "2026-12-07T06:20:00"}
    plugin_registry.FRAGMENTS["merge.lane"].append(("fake", lambda repo, spec, now: lane))

    def judge():
        rf = cf.gather(conn, [a, b], NOW)["edge"]
        return codestage.judge(a, rf, NOW), codestage.judge(b, rf, NOW), rf
    return judge


def test_a_waiting_batch_is_proof_that_the_gate_runs(conn, monkeypatch, tmp_path):
    """미리 돌리기 말고 push 회차가 띄운 게이트는 `running_since` 가 없다 — 기다리는 행이 도는 중의 증거다."""
    import pcs
    judge = _edge_gate(conn, monkeypatch, tmp_path)
    plain = judge()
    assert plain[0]["word"] == plain[1]["word"] == "배치 게이트 대기" and plain[2]["gate"]["waiting"] == ""
    rid = _wait_row(conn)
    a, b, _rf = judge()
    assert (a["k"], a["word"], a["det"]) == ("run", "배치 게이트 도는 중", "EdgeSquare 배치 게이트가 시험 줄 1번째 · 3분째")
    assert b == plain[1]                                     # 기다리기 시작한 뒤의 머지는 이 회차에 안 든다
    pcs.run_update(conn, rid, now=NOW.timestamp(), pc="lg", state="running")
    assert judge()[:2] == plain[:2]                          # 기다림이 끝나면 오늘 글


def test_a_waiting_batch_keeps_the_known_gate_start(conn, monkeypatch, tmp_path):
    since = (NOW - dt.timedelta(minutes=30)).strftime(cf.ISO)
    judge = _edge_gate(conn, monkeypatch, tmp_path, running=since)
    _wait_row(conn)
    a, _b, rf = judge()
    assert rf["gate"]["running_since"] == since and a["det"].endswith("배치 게이트가 시험 줄 1번째 · 3분째")


@pytest.mark.parametrize("over", [
    {"repo": "watchdog"}, {"caller": "session"}, {"caller": "merge"}, {"state": "running"},
    {"beat": NOW - dt.timedelta(seconds=121)}])
def test_only_this_repos_live_waiting_batch_counts(conn, monkeypatch, tmp_path, over):
    judge = _edge_gate(conn, monkeypatch, tmp_path)
    plain = judge()
    _wait_row(conn, **over)
    assert judge() == plain


def test_repo_without_a_gate_gains_none(conn, monkeypatch, tmp_path):
    judge = _edge_gate(conn, monkeypatch, tmp_path, gate=False)
    _wait_row(conn)
    a, _b, rf = judge()
    assert rf["gate"] is None and a["word"] == "push 대기"


def test_repositories_share_one_reading_of_the_line(conn, monkeypatch, tmp_path):
    """저장소마다 다시 읽으면 배치 게이트가 여럿 기다릴 때 이슈 목록이 그만큼 느려진다."""
    import linestate
    _edge_gate(conn, monkeypatch, tmp_path)
    monkeypatch.setitem(config.MERGE_REPOS, "two", {**config.MERGE_REPOS["edge"], "label": "Two"})
    seen, real = [], linestate.read
    monkeypatch.setattr(linestate, "read", lambda *a, **k: seen.append(1) or real(*a, **k))
    assert [rf["gate"]["waiting"] for rf in cf.gather(conn, [], NOW).values()] == ["", ""] and seen == []     # 기다리는 배치가 없으면 안 읽는다
    _wait_row(conn)
    _wait_row(conn, repo="two")
    got = cf.gather(conn, [], NOW)
    assert [got[k]["gate"]["waiting"] for k in ("edge", "two")] == ["시험 줄 1번째 · 3분째", "시험 줄 2번째 · 3분째"]
    assert len(seen) == 1
