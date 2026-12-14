"""이슈 #262 — 후속 인계의 「머지 완료 시 재개」 축(`wait:merge`).

#261 이 '푸시대기 판'으로 등록된 사고의 수리: 코드 후속은 부모 브랜치의
**로컬 develop 머지**만 전제하는데 관제소의 재개 축이 push 감지(평일 09:00
배치)뿐이라 세션이 가장 가까운 `--wait-push` 를 골랐고 하루를 놀렸다.

양 상태 매트릭스(공리 1)로 잰다 — 태그가 붙는 갈래와 안 붙는 갈래, 발사가
되는 갈래(태그 제거)와 안 되는 갈래(태그 유지)를 각각 한 번씩."""
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import batch
import config
import issues
import merge_worker
import notify
from helpers import capture_notes, notices_to_phone
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _quiet_notify(monkeypatch):
    capture_notes(monkeypatch)


def _followup_id(text):
    return int(text.splitlines()[0].split("#")[1].split(" ")[0])


# ── handoff API: 태그 부착 갈래 / 생략 갈래 ─────────────────────────────

def test_handoff_wait_merge_tags_and_skips_launch(conn, monkeypatch):
    iid = tracker.create(conn, "부모", tags="proj", size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="deadbeef", auto_next=1)
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("wait_merge 인데 발사됐다"))
    code, text = issues.handle_handoff_api(iid, "코드 후속", "본문",
                                           wait_merge="1")
    assert code == 200 and "wait:merge" in text
    new = tracker.get(conn, _followup_id(text))
    assert sorted(new["tags"].split(",")) == ["proj", "wait:merge"]
    assert new["parent_id"] == iid


def test_handoff_wait_merge_skipped_when_parent_already_merged(conn,
                                                               monkeypatch):
    """부모 머지가 이미 끝났고 대기 중 요청이 없으면 태그를 달지 않는다 —
    깨울 이벤트가 안 오는 태그는 영구 대기다. 보통 갈래(auto_next → 발사)로
    흐르고 응답이 그 사실을 말한다."""
    iid = tracker.create(conn, "부모", size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="deadbeef", auto_next=1)
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "merged", "abc1234")
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, nid, last, **kw: launched.append(nid)
                        or "launched · x")
    code, text = issues.handle_handoff_api(iid, "코드 후속", "", wait_merge="1")
    assert code == 200 and "wait:merge 생략" in text
    nid = _followup_id(text)
    assert "wait:merge" not in (tracker.get(conn, nid)["tags"] or "")
    assert launched == [nid]


def test_handoff_wait_merge_kept_when_a_request_is_still_pending(conn,
                                                                 monkeypatch):
    """옛 요청이 merged 여도 새 요청이 큐에 있으면 그 머지를 기다린다."""
    iid = tracker.create(conn, "부모", size="M")
    r1 = tracker.merge_req_create(conn, iid, "feature-1", "초록")
    tracker.merge_req_mark(conn, r1, "merged", "abc1234")
    tracker.merge_req_create(conn, iid, "feature-2", "초록")   # waiting
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("대기해야 한다"))
    code, text = issues.handle_handoff_api(iid, "후속", "", wait_merge="1")
    assert code == 200 and "wait:merge —" in text
    assert "wait:merge" in tracker.get(conn, _followup_id(text))["tags"]


def test_handoff_push_wins_over_merge_when_both(conn, monkeypatch):
    iid = tracker.create(conn, "부모", size="M")
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("발사되면 안 된다"))
    code, text = issues.handle_handoff_api(iid, "후속", "", wait_push="1",
                                           wait_merge="1")
    tags = tracker.get(conn, _followup_id(text))["tags"].split(",")
    assert "wait:push" in tags and "wait:merge" not in tags


def test_handoff_does_not_inherit_parent_wait_tags(conn, monkeypatch):
    """부모가 대기 중이어도 후속은 그 대기를 물려받지 않는다 — 물려받으면
    이벤트 한 번에 부모·자식이 같이 깨어난다(_spawn_child 와 같은 원칙)."""
    iid = tracker.create(conn, "부모", tags="wait:merge,proj", size="M")
    code, text = issues.handle_handoff_api(iid, "후속", "")
    assert code == 200
    assert tracker.get(conn, _followup_id(text))["tags"] == "proj"
    assert "wait:merge" in tracker.get(conn, iid)["tags"]   # 부모 것은 그대로


# ── batch.resume_on_merge: 발사 갈래 / 실패 갈래 / 범위 / 상한 ──────────

def test_resume_on_merge_launches_children_only(conn, monkeypatch):
    """대상은 자식뿐 — 머지된 이슈 자신·남의 사슬·태그 없는 자식·끝난 자식은
    건드리지 않는다(자신 제외는 독립 리뷰 Important 1: 등록 세션이 살아 있는
    시점이라 재발사 가드·fail-open 둘 다 나쁜 결과다)."""
    parent = tracker.create(conn, "부모", tags="wait:merge", size="M")
    child = tracker.create(conn, "자식", tags="ci,wait:merge", parent_id=parent, size="M")
    other = tracker.create(conn, "남의 사슬", tags="wait:merge", size="M")
    plain = tracker.create(conn, "무관 자식", parent_id=parent, size="M")
    done = tracker.create(conn, "끝난 자식", tags="wait:merge", parent_id=parent, size="M")
    tracker.update(conn, done, state="done")
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw:
                        launched.append((iid, kw["why"]))
                        or "launched · ab12cd34 (머지 재개)")
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: sent.append(kind) or True)
    n, summary = batch.resume_on_merge(parent, "abc1234def", branch="i1-x")
    assert n == 1
    assert launched == [(child, "머지 재개")]
    assert tracker.get(conn, parent)["tags"] == "wait:merge"  # 자신은 불변
    assert tracker.get(conn, child)["tags"] == "ci"           # 1회성 표식 제거
    assert tracker.get(conn, other)["tags"] == "wait:merge"   # 남의 사슬 불변
    assert tracker.get(conn, plain)["tags"] == ""
    assert any(t.startswith("[머지 재개]") and "abc1234" in t
               for t in (e["text"] for e in tracker.logs(conn, child)))
    assert f"#{child}" in summary and sent == ["merge_resume"]


def test_resume_on_merge_skips_hold_child_but_says_so(conn, monkeypatch):
    """hold 는 사람이 세운 판 — 깨우지 않되 조용히 넘기지도 않는다(독립 리뷰
    Important 2). 반대 갈래(open → 발사)는 위 테스트가 잰다."""
    parent = tracker.create(conn, "부모", size="M")
    held = tracker.create(conn, "보류 자식", tags="wait:merge", parent_id=parent, size="M")
    tracker.update(conn, held, state="hold")
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("hold 판이 발사됐다"))
    n, summary = batch.resume_on_merge(parent, "abc1234")
    assert n == 0 and f"#{held} 사람이 보류했다" in summary
    assert tracker.get(conn, held)["tags"] == "wait:merge"    # 태그 유지
    assert tracker.get(conn, held)["state"] == "hold"
    assert any(t.startswith("[머지 재개 보류]")
               for t in (e["text"] for e in tracker.logs(conn, held)))


def test_resume_on_merge_failed_launch_keeps_tag_and_tells_truth(conn,
                                                                  monkeypatch):
    parent = tracker.create(conn, "부모", size="M")
    child = tracker.create(conn, "자식", tags="wait:merge", parent_id=parent, size="M")
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: "launch-blocked: 프리플라이트 실패 — x")
    n, summary = batch.resume_on_merge(parent, "abc1234")
    assert n == 0
    assert tracker.get(conn, child)["tags"] == "wait:merge"   # 태그 유지
    logs = [e["text"] for e in tracker.logs(conn, child)]
    assert any(t.startswith("[머지 재개 실패]") for t in logs)
    assert not any(t.startswith("[머지 재개]") and "자동 발사" in t
                   for t in logs)


def test_resume_on_merge_nothing_waiting_is_silent(conn, monkeypatch):
    parent = tracker.create(conn, "부모", size="M")
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("대상이 없는데 발사됐다"))
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda *a, **kw: sent.append(a) or True)
    assert batch.resume_on_merge(parent, "abc1234") == (0, "")
    assert sent == []


def test_resume_on_merge_caps_launches(conn, monkeypatch):
    parent = tracker.create(conn, "부모", size="M")
    ids = [tracker.create(conn, f"자식{i}", tags="wait:merge", parent_id=parent, size="M")
           for i in range(5)]
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: launched.append(iid)
                        or "launched · x (머지 재개)")
    n, summary = batch.resume_on_merge(parent, "abc1234")
    assert n == batch.PUSH_RESUME_MAX and launched == ids[:batch.PUSH_RESUME_MAX]
    for over in ids[batch.PUSH_RESUME_MAX:]:
        assert tracker.get(conn, over)["tags"] == "wait:merge"
    assert "상한" in summary


def test_resume_on_merge_uses_callers_connection(conn, monkeypatch):
    """워커가 자기 conn 을 넘기면 닫지 않는다 — 뒤이어 워커가 같은 conn 으로
    로그를 쓴다."""
    parent = tracker.create(conn, "부모", size="M")
    tracker.create(conn, "자식", tags="wait:merge", parent_id=parent, size="M")
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: "launched · x")
    batch.resume_on_merge(parent, "abc1234", conn=conn)
    conn.execute("SELECT 1").fetchone()          # 닫혔으면 ProgrammingError


# ── 머지 워커 성공 갈래가 실제로 부른다 ─────────────────────────────────

def _sh(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                       text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    _sh(r, "init", "-b", "develop")
    _sh(r, "config", "user.email", "t@t")
    _sh(r, "config", "user.name", "t")
    (r / "a.txt").write_text("base\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "base")
    _sh(r, "checkout", "-b", "feature")
    (r / "b.txt").write_text("feature\n")
    _sh(r, "add", "."); _sh(r, "commit", "-m", "feature work")
    _sh(r, "checkout", "develop")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(r))
    return r


def test_worker_success_path_resumes_wait_merge_child(conn, repo, monkeypatch):
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    parent = tracker.create(conn, "부모", size="M")
    child = tracker.create(conn, "코드 후속", tags="wait:merge",
                           parent_id=parent, size="M")
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: launched.append(iid)
                        or "launched · ab12cd34 (머지 재개)")
    rid = tracker.merge_req_create(conn, parent, "feature", "esq-test 초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert ok and verdict == "ok", summary
    assert launched == [child]
    assert tracker.get(conn, child)["tags"] == ""
    sha = _sh(repo, "rev-parse", "--short", "HEAD")
    assert any(t.startswith("[머지 재개]") and sha in t
               for t in (e["text"] for e in tracker.logs(conn, child)))
    assert any("[머지 재개] 대기 후속 1건 발사" in e["text"]
               for e in tracker.logs(conn, parent))


def test_worker_resume_error_does_not_poison_merge(conn, repo, monkeypatch):
    """재개 코드가 터져도 머지는 사실이다 — 성공으로 답하고 로그 한 줄."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    parent = tracker.create(conn, "부모", size="M")
    tracker.create(conn, "후속", tags="wait:merge", parent_id=parent, size="M")

    def _boom(*a, **kw):
        raise RuntimeError("발사기 고장")
    monkeypatch.setattr(batch, "resume_on_merge", _boom)
    rid = tracker.merge_req_create(conn, parent, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert ok and verdict == "ok", summary
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    assert any("[머지 재개 실패]" in e["text"] and "발사기 고장" in e["text"]
               for e in tracker.logs(conn, parent))


def test_worker_timeout_but_landed_path_also_resumes(conn, repo, monkeypatch):
    """타임아웃-커밋잔존 갈래(post-merge 훅이 60초를 넘기는 EdgeSquare 의 일상
    경로)도 재개를 부른다 — 독립 리뷰 Important 3: 정상 갈래만 테스트하면
    이 갈래의 호출을 지워도 초록이다. 픽스처는 test_merge_worker 의 것과 같이
    진짜 느린 훅 + 진짜 짧은 타임아웃이다."""
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    monkeypatch.setattr(merge_worker, "GIT_TIMEOUT_SEC", 2)
    hp = repo / ".git" / "hooks" / "post-merge"
    hp.write_text("#!/bin/sh\nsleep 6\nexit 0\n")
    hp.chmod(0o755)
    monkeypatch.setattr(merge_worker, "launch_repair",
                        lambda row, verdict, detail: pytest.fail("수리 발사"))
    parent = tracker.create(conn, "부모", size="M")
    child = tracker.create(conn, "코드 후속", tags="wait:merge",
                           parent_id=parent, size="M")
    launched = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda c, iid, last, **kw: launched.append(iid)
                        or "launched · ab12cd34 (머지 재개)")
    rid = tracker.merge_req_create(conn, parent, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert ok and verdict == "ok", summary
    assert tracker.merge_req(conn, rid)["state"] == "merged"
    assert launched == [child]
    assert tracker.get(conn, child)["tags"] == ""


def test_worker_logs_failure_prefix_when_nothing_launched(conn, repo,
                                                          monkeypatch):
    monkeypatch.setattr(merge_worker, "run_gate",
                        lambda spec, b, base, _rid=None, _msg=None: (True, "게이트 초록"))
    parent = tracker.create(conn, "부모", size="M")
    tracker.create(conn, "후속", tags="wait:merge", parent_id=parent, size="M")
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: "launch-blocked: 프리플라이트 실패")
    rid = tracker.merge_req_create(conn, parent, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "")
    ok, summary, verdict = merge_worker.process(rid)
    assert ok, summary
    logs = [e["text"] for e in tracker.logs(conn, parent)]
    assert any(t.startswith("[머지 재개 실패] 대기 후속 0건") for t in logs)
    assert not any(t.startswith("[머지 재개] 대기 후속") for t in logs)


# ── close 가드·분할 파서·승계 ───────────────────────────────────────────

def test_wait_kind_and_strip():
    assert issues._wait_kind("a,wait:merge") == "merge"
    assert issues._wait_kind("wait:merge,wait:push") == "push"
    assert issues._wait_kind("a") == ""
    assert issues._strip_wait("a,wait:push,wait:merge,b") == "a,b"


def test_spawn_child_strips_inherited_wait_merge(conn):
    parent = tracker.create(conn, "부모", tags="wait:merge,proj", size="M")
    row = tracker.get(conn, parent)
    kid = issues._spawn_child(conn, row, "다음 판")
    assert tracker.get(conn, kid)["tags"] == "proj"
    kid2 = issues._spawn_child(conn, row, "머지 대기 판", wait_merge=True)
    assert sorted(tracker.get(conn, kid2)["tags"].split(",")) == [
        "proj", "wait:merge"]


def test_close_does_not_launch_wait_merge_pan(conn, monkeypatch):
    """다음 판이 머지 대기면 close 연결이 발사하지 않는다 — 머지 워커가
    그 시점에 태그 단위로 쏜다(wait:push 가드와 같은 원칙)."""
    iid = tracker.create(conn, "판 1", size="M")
    nxt = tracker.create(conn, "판 2", tags="wait:merge", parent_id=iid, size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="abcd1234", auto_next=1)
    conn.execute(
        "INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
        (iid, "결과 리포트", 1, "2026-08-15T00:00:00"))
    conn.commit()
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 다음 판 안내(`next_round`)는 기록 갈래다(#20415 판 2)
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("머지 대기 판이 발사됐다"))
    code, out = issues.handle_close_api(iid, "판 1 끝", end="완료")
    assert code == 200, out
    assert f"next: #{nxt}" in out
    assert "next-wait: merge 대기 판" in out
    assert tracker.get(conn, nxt)["tags"] == "wait:merge"
    assert any("merge 감지 시 자동 재개" in p.get("body", "") for p in sent)


def test_split_prompt_mentions_merge_axis(conn):
    iid = tracker.create(conn, "큰 작업", size="M")
    prompt = issues.milestone_prompt(tracker.get(conn, iid))
    assert "push | merge | 결정" in prompt


def test_followup_block_recommends_wait_merge_for_code_followups():
    text = issues.followup_block(7, 30, True)
    assert "--wait-merge" in text and "--wait-push" in text
    assert text.index("--wait-merge") < text.index("--wait-push")


# ── CLI 파서 ─────────────────────────────────────────────────────────────

def _load_cli():
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "bin", "issue-followup")
    loader = importlib.machinery.SourceFileLoader("issue_followup_cli", path)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_cli_parses_wait_merge_and_rejects_both():
    cli = _load_cli()
    (iid, title, body, launch, wp, wm, outside, size,
     _owner, _deps) = cli.parse_args(["x", "12", "후속", "--wait-merge"])
    assert (iid, title, wp, wm, size) == (12, "후속", "", "1", "")
    with pytest.raises(SystemExit):
        cli.parse_args(["x", "12", "후속", "--wait-merge", "--wait-push"])


# ── owner/dep 은 새 이슈에만(이슈 #703) ─────────────────────────────────

def _fake_resp(text):
    class _R:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return text.encode("utf-8")
    return _R()


def test_owner_dep_applied_when_a_new_followup_issue_is_created(monkeypatch):
    """`followup #<new_id>` — 새 이슈가 실제로 생겼으니 owner/dep 을 그
    번호에 붙이는 두 번째 PATCH 를 부른다."""
    cli = _load_cli()
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        if len(calls) == 1:
            return _fake_resp("followup #99 — http://ops.example/issues/99")
        return _fake_resp("")

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    cli.main(["issue-followup", "12", "후속", "--owner", "me"])
    assert len(calls) == 2
    assert calls[1] == "http://ops.example/api/issues/99"


def test_owner_dep_not_applied_on_scope_continue(monkeypatch, capsys):
    """`continue #<parent>` — 합격선 이어붙이기라 새 이슈가 없다. 그 번호는
    **부모**(지금 세션이 돌고 있는 그 이슈, 대개 owner='claude')다. owner/dep
    을 거기 적용하면 이미 확정된 부모의 owner 를 조용히 지워 위임 큐에서
    빠뜨린다 — 새로 만든 게 없는데 기존 확정을 건드리면 안 된다.

    수리 라운드 3(재검토 Important) — "반영 안 함" 안내가 표준출력에 있으면
    라운드 2 가 막 고친 것과 같은 결함(같은 채널·자리·종료코드)이다. 표준에러로
    옮기고, 종료코드는 **의도적으로 0** — 이건 실패가 아니라 라운드 1 이 정한
    정책대로다(이유는 `bin/issue-followup`의 코드 주석 참조)."""
    cli = _load_cli()
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        return _fake_resp("continue #12 — http://ops.example/issues/12")

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    cli.main(["issue-followup", "12", "후속", "--owner", "claude"])  # 예외 없음(exit 0)
    assert len(calls) == 1  # 두 번째(PATCH) 호출이 없다 — 부모를 안 건드렸다

    captured = capsys.readouterr()
    assert captured.out.strip() == "continue #12 — http://ops.example/issues/12"
    assert "owner/dep 반영 안 함" in captured.err
    assert "issue set 12" in captured.err  # 되짚을 명령이 실린다


def test_owner_claude_fold_notice_lands_on_stderr_not_stdout(monkeypatch,
                                                              capsys):
    """수리 라운드 3(재검토 지적) — round 2 가 옮긴 "제안으로 접혔다" 안내의
    새 위치(표준에러)를 못 박는 테스트가 없었다. 위 성공 테스트들은
    `--owner me` 를 쓰거나 `--owner` 를 아예 안 써서 이 분기
    (`if owner == "claude":`)를 안 탄다."""
    cli = _load_cli()

    def fake_urlopen(req, timeout=None):
        return _fake_resp("followup #99 — http://ops.example/issues/99")

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")

    cli.main(["issue-followup", "12", "후속", "--owner", "claude"])

    captured = capsys.readouterr()
    assert captured.out.strip() == "followup #99 — http://ops.example/issues/99"
    assert "제안으로 접혔다" in captured.err


def test_owner_dep_patch_failure_exits_nonzero_and_warns_on_stderr(
        monkeypatch, capsys):
    """수리 라운드 2(독립 리뷰 Important) — owner/dep PATCH 가 실패하면
    표준출력의 `followup #N …` 응답 1행 계약은 그대로 두고, 경고는
    표준에러로, 종료는 0 이 아니게. 안 그러면 `--dep` 없는 후속이 owner_hint
    만 없는 깨끗한 행처럼 남아 triage chip 이 🟢 준비로 계산되고 Task 9
    자동발사가 선행 미완인 일에 세션을 붙인다."""
    cli = _load_cli()
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        if len(calls) == 1:
            return _fake_resp("followup #99 — http://ops.example/issues/99")
        raise cli.urllib.error.HTTPError(
            req.full_url, 400, "Bad Request", {},
            io.BytesIO(json.dumps(
                {"error": "--dep 은 이슈 번호다: abc"}).encode("utf-8")))

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")

    with pytest.raises(SystemExit) as e:
        cli.main(["issue-followup", "12", "후속", "--dep", "367"])
    assert e.value.code != 0

    captured = capsys.readouterr()
    assert captured.out.strip() == "followup #99 — http://ops.example/issues/99"
    assert "owner/dep 반영 실패" in captured.err
    assert "--dep 은 이슈 번호다" in captured.err  # 서버 사유 그대로
    assert "issue set 99" in captured.err          # 되짚을 명령이 실린다


def test_owner_dep_patch_success_exits_zero(monkeypatch):
    """성공한 PATCH 는 종료코드를 안 바꾼다 — 실패 전용 회귀 방지."""
    cli = _load_cli()
    calls = []

    def fake_urlopen(req, timeout=None):
        calls.append(req.full_url)
        return _fake_resp("followup #99 — http://ops.example/issues/99")

    monkeypatch.setattr(cli.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_OPS", "http://ops.example")
    cli.main(["issue-followup", "12", "후속", "--owner", "me"])  # 예외 없음
    assert len(calls) == 2
