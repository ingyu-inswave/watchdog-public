"""이슈 #487 — 합격선 안 잔여는 새 번호를 안 딴다(이어달리기).

spec: tools/watchdog/specs/2026-09-10-issue-continuation-design.md
"""
import issues


# ── Task 1: 합격선 구획 파서 ────────────────────────────────────────────

def test_scope_marker_roundtrip():
    """빈 본문에 합격선을 넣으면 마커 구획이 서고, 그대로 읽힌다."""
    body = issues.apply_scope("", "이어달리기 구현\n- 밖: 소급 분류는 밖")
    assert issues.has_scope(body)
    assert issues.scope_section(body) == "이어달리기 구현\n- 밖: 소급 분류는 밖"


def test_scope_preserves_text_outside_markers():
    """마커 밖 본문은 바이트 그대로 남는다."""
    body = issues.apply_scope("앞 문장\n", "합격선 A")
    assert body.startswith("앞 문장\n")
    assert "합격선 A" in body


def test_scope_replaces_existing_block():
    """재호출은 덮어쓴다(멱등) — 구획이 둘로 늘지 않는다."""
    body = issues.apply_scope("본문", "옛 합격선")
    body2 = issues.apply_scope(body, "새 합격선")
    assert issues.scope_section(body2) == "새 합격선"
    assert body2.count(issues.SCOPE_BEGIN) == 1


def test_scope_absent_reads_empty():
    """마커가 없으면 '' — 호출자가 fail-open 으로 흘린다."""
    assert issues.has_scope("그냥 본문") is False
    assert issues.scope_section("그냥 본문") == ""
    assert issues.scope_section(None) == ""


def test_scope_broken_pair_reads_empty():
    """짝이 깨진 마커도 '' 다 — 반쪽 구획을 본문으로 오독하지 않는다."""
    assert issues.scope_section(f"{issues.SCOPE_BEGIN}\n## 합격선\n\n내용") == ""


# ── 회귀 그물: 판 짜기 구획은 그대로여야 한다 ──────────────────────────

def test_milestone_block_unchanged_by_refactor():
    """공통 헬퍼로 바꿔도 이정표 구획의 관측 동작은 그대로다."""
    body = issues.apply_milestone("앞 문장", "판 1\n판 2")
    assert issues.has_milestone(body)
    assert issues.milestone_section(body) == "판 1\n판 2"
    assert body.startswith("앞 문장")
    body2 = issues.apply_milestone(body, "판 3")
    assert issues.milestone_section(body2) == "판 3"
    assert body2.count(issues.MILESTONE_BEGIN) == 1


def test_milestone_and_scope_coexist():
    """두 구획이 한 본문에 함께 살아도 서로를 먹지 않는다."""
    body = issues.apply_milestone("", "판 1")
    body = issues.apply_scope(body, "합격선 X")
    assert issues.milestone_section(body) == "판 1"
    assert issues.scope_section(body) == "합격선 X"


# ── Task 2: 합격선 기록 API ────────────────────────────────────────────

import console  # noqa: E402
import sessguard  # noqa: E402
import tracker  # noqa: E402
from helpers import write_session  # noqa: E402


def _mkissue(conn, title="판", body=""):
    return tracker.create(conn, title, body=body, size="M")


def test_scope_api_writes_section(tmp_path, monkeypatch):
    """POST 본문이 이슈 본문의 합격선 구획으로 들어간다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn, body="원래 본문")
    conn.close()
    code, text = issues.handle_scope_api(iid, "A 를 한다\n- 밖: B 는 밖")
    assert code == 200
    assert text.splitlines()[0] == f"scope #{iid} — {issues.OPS_SVC_BASE}/issues/{iid}"
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    assert issues.scope_section(row["body"]) == "A 를 한다\n- 밖: B 는 밖"
    assert "원래 본문" in row["body"]


def test_scope_api_warns_without_outside_line(tmp_path, monkeypatch):
    """`- 밖:` 이 없으면 경고를 붙이되 등록은 한다(거부하지 않는다)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn)
    conn.close()
    code, text = issues.handle_scope_api(iid, "A 를 한다")
    assert code == 200
    assert "warn" in text and "밖" in text
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    assert issues.has_scope(row["body"])


def test_scope_api_rejects_empty_and_missing(tmp_path, monkeypatch):
    """빈 합격선은 400, 없는 이슈는 404."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn)
    conn.close()
    assert issues.handle_scope_api(iid, "   ")[0] == 400
    assert issues.handle_scope_api(999999, "A")[0] == 404


def test_scope_route_is_allowlisted():
    """허용목록이 첫 관문이다 — 여기 없으면 raw 분기가 아예 못 받는다."""
    assert console.parse_issue_path("/issues/12/scope") == (12, "scope")
    assert console.is_scope_call("/issues/12/scope") is True
    assert console.is_scope_call("/issues/12/close") is False


# ── Task 3: 겹침 제외 ──────────────────────────────────────────────────
# 가드는 이슈 #841 에서 `sessguard`(CLI 레지스트리 + /proc)로 바뀌었다. 옛 그물은
# `live_sessions_of`·`_launch_agents` 를 바꿔 「도는 세션」을 흉내 냈지만, 새 가드는 그 둘을
# 안 본다 — 같은 시나리오를 레지스트리 파일로 옮겼다(제외 인자 `exclude_bg` 는 `caller` 다).

def _live_sessions(conn, iid, monkeypatch, *bgs, status="busy"):
    """이슈에 묶인 산 세션을 세운다 — 발사 행과 레지스트리 파일이 bg 마다 한 쌍이다.

    프로세스는 `sessguard.proc_start` 표로 산 것으로 만든다(진짜 `/proc` 를 안 건드린다).
    `busy` 는 일하는 중 — 이어달리기를 부른 현 세션 자신의 모양이다."""
    alive = {}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    for pid, bg in enumerate(bgs, start=11):
        sid = f"{bg}-1111-4222-8333-944455556666"
        tracker.add_session(conn, iid, "t", sid, bg)
        write_session(sessguard.root(), sid, pid=pid, status=status)
        alive[pid] = "100"


def test_auto_launch_blocks_on_live_session(tmp_path, monkeypatch):
    """호출자 인자가 없으면 일하는 세션 위로는 발사하지 않는다(fail-closed)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn)
    _live_sessions(conn, iid, monkeypatch, "aaaaaaaa")
    line = issues._auto_launch(conn, iid, {})
    conn.close()
    assert line.startswith("launch-blocked")
    assert "aaaaaaaa(일하는 중)" in line


def test_auto_launch_skips_only_the_caller(tmp_path, monkeypatch):
    """현 세션(caller) 하나만 빼면 가드를 통과한다 — 발사 단계까지 간다.

    caller 만으로는 인계 잠금이 안 남는다(`lease_kind` 가 있어야 남는다)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn)
    _live_sessions(conn, iid, monkeypatch, "aaaaaaaa")
    line = issues._auto_launch(conn, iid, {}, caller="aaaaaaaa")
    leases = tracker.leases_open(conn, iid)
    conn.close()
    assert line.startswith("launched"), line
    assert leases == []


def test_auto_launch_still_blocks_on_other_live(tmp_path, monkeypatch):
    """제외는 한 개다 — 다른 세션이 또 돌면 여전히 차단된다. 사유에는 호출자가 안 나온다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn)
    _live_sessions(conn, iid, monkeypatch, "aaaaaaaa", "bbbbbbbb")
    line = issues._auto_launch(conn, iid, {}, caller="aaaaaaaa")
    conn.close()
    assert line.startswith("launch-blocked")
    assert "bbbbbbbb(일하는 중)" in line and "aaaaaaaa" not in line


# ── Task 4: 기본값 역전 ────────────────────────────────────────────────

def _count_issues(conn):
    return conn.execute("SELECT COUNT(*) c FROM issue").fetchone()["c"]


def test_handoff_with_scope_does_not_create_issue(tmp_path, monkeypatch):
    """합격선이 있으면 새 번호를 안 딴다 — 이슈 행 수가 그대로다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", "A 를 한다\n- 밖: B"))
    before = _count_issues(conn)
    conn.close()
    code, text = issues.handle_handoff_api(iid, "남은 몫", "상세")
    assert code == 200
    assert text.splitlines()[0] == f"continue #{iid} — {issues.OPS_SVC_BASE}/issues/{iid}"
    conn = tracker.connect()
    assert _count_issues(conn) == before
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert any("[잔여] 남은 몫" in t for t in logs)


def test_handoff_outside_creates_issue(tmp_path, monkeypatch):
    """--outside 는 종전대로 새 이슈를 만든다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", "A\n- 밖: B"))
    before = _count_issues(conn)
    conn.close()
    code, text = issues.handle_handoff_api(iid, "별건", "", outside="B 영역이라 밖")
    assert code == 200
    assert text.splitlines()[0].startswith("followup #")
    conn = tracker.connect()
    assert _count_issues(conn) == before + 1
    conn.close()


def test_handoff_without_scope_is_unchanged(tmp_path, monkeypatch):
    """합격선이 없으면 현행과 완전히 같다 — 이 판의 안전 하락."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body="합격선 없는 본문")
    before = _count_issues(conn)
    conn.close()
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert text.splitlines()[0].startswith("followup #")
    conn = tracker.connect()
    assert _count_issues(conn) == before + 1
    conn.close()


def test_handoff_wait_merge_stays_on_same_issue(tmp_path, monkeypatch):
    """합격선 이슈의 wait:merge 도 새 번호를 안 딴다 — 같은 이슈가 자기 머지를 기다린다(이슈 #1779 D2-3,
    종전 「자식으로 떨어진다」를 바꿨다 — 상세는 tests/test_pan_wait_merge.py)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", "A\n- 밖: B"))
    assert tracker.merge_req_create(conn, iid, "i1-a", "초록")
    before = _count_issues(conn)
    conn.close()
    code, text = issues.handle_handoff_api(iid, "머지 뒤 확인", "", wait_merge="1")
    assert code == 200
    assert text.splitlines()[0].startswith(f"continue #{iid}")
    conn = tracker.connect()
    assert _count_issues(conn) == before
    assert "wait:merge" in (tracker.get(conn, iid)["tags"] or "").split(",")
    conn.close()


def test_handoff_continue_no_launch(tmp_path, monkeypatch):
    """이어붙이기 + --no-launch 는 잔여만 남기고 발사하지 않는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    called = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **k: called.append(1) or "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", "A\n- 밖: B"))
    conn.close()
    code, text = issues.handle_handoff_api(iid, "결정 대기", "", launch="0")
    assert code == 200
    assert "미발사" in text
    assert called == []


def test_handoff_continue_wait_push_tags_same_issue(tmp_path, monkeypatch):
    """이어붙이기 + --wait-push 는 그 이슈에 태그를 얹고 발사하지 않는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    called = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **k: called.append(1) or "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", "A\n- 밖: B"))
    conn.close()
    code, text = issues.handle_handoff_api(iid, "CI 확인", "", wait_push="1")
    assert code == 200
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    assert "wait:push" in row["tags"]
    assert called == []


def test_handoff_continue_wait_push_twice_no_duplicate_tag(tmp_path,
                                                           monkeypatch):
    """같은 이슈에 --wait-push 를 두 번 걸어도 태그는 한 번만 남는다.

    이어붙이기는 같은 이슈에 회차를 쌓으므로 같은 깃발을 여러 회차가 건다 —
    새 번호를 따던 종전 갈래에는 없던 자리다. 2026-09-10 라이브 스모크에서
    `관제소,wait:push,wait:push` 가 실제로 저장됐다. 위 이웃 테스트가
    `in` 검사라 이 회귀를 통과시켰으므로, 여기서는 태그열 전체를 센다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", "A\n- 밖: B"))
    tracker.update(conn, iid, tags="관제소")
    conn.close()
    for _ in range(2):
        code, _text = issues.handle_handoff_api(iid, "CI 확인", "",
                                                wait_push="1")
        assert code == 200
    conn = tracker.connect()
    tags = tracker.get(conn, iid)["tags"].split(",")
    conn.close()
    assert tags.count("wait:push") == 1, tags
    assert tags == ["관제소", "wait:push"]


# ── Task 5: CLI --outside ──────────────────────────────────────────────

import importlib.util  # noqa: E402
import importlib.machinery  # noqa: E402
import os as _os  # noqa: E402
import pytest  # noqa: E402


def _load_followup_cli():
    """bin/issue-followup 은 확장자가 없어 일반 import 가 안 된다."""
    path = _os.path.join(_os.path.dirname(_os.path.dirname(
        _os.path.abspath(issues.__file__))), "watchdog", "bin", "issue-followup")
    if not _os.path.exists(path):
        path = _os.path.join(_os.path.dirname(
            _os.path.abspath(issues.__file__)), "bin", "issue-followup")
    spec = importlib.util.spec_from_loader(
        "followup_cli", importlib.machinery.SourceFileLoader("followup_cli", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_followup_cli_parses_outside():
    """--outside 는 값을 받아 7번째 항목으로 나온다."""
    cli = _load_followup_cli()
    parsed = cli.parse_args(["issue-followup", "12", "별건", "--outside", "B 라서"])
    assert parsed[0] == 12
    assert parsed[1] == "별건"
    assert parsed[6] == "B 라서"


def test_followup_cli_rejects_bare_outside():
    """값 없는 --outside 는 usage 로 죽는다 — 근거 없는 새 번호를 막는다."""
    cli = _load_followup_cli()
    with pytest.raises(SystemExit):
        cli.parse_args(["issue-followup", "12", "별건", "--outside"])


def test_followup_cli_default_has_no_outside():
    """평소엔 빈 값 — 기본은 이어붙이기다."""
    cli = _load_followup_cli()
    assert _load_followup_cli().parse_args(
        ["issue-followup", "12", "잔여"])[6] == ""



def _load_scope_cli():
    """bin/issue-scope 도 확장자가 없다 — issue-followup 과 같은 길로 싣는다."""
    path = _os.path.join(_os.path.dirname(_os.path.abspath(issues.__file__)), "bin", "issue-scope")
    spec = importlib.util.spec_from_loader(
        "scope_cli", importlib.machinery.SourceFileLoader("scope_cli", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_scope_cli_carries_run_and_avoid_lines():
    """고객 판의 두 칸(이슈 #1477)이 구획 줄로 실린다 — 순서는 밖·실행 조건·피할 방식."""
    _, text = _load_scope_cli().parse_args(
        ["issue-scope", "12", "가이드 개정", "--avoid", "테이블 추가", "--run", "KB 윈도우 에이전트",
         "--out", "영문판"])
    assert text == ("가이드 개정\n- 밖: 영문판\n- 고객 실행 조건: KB 윈도우 에이전트"
                    "\n- 피하고 싶은 방식: 테이블 추가")


def test_scope_cli_without_fields_is_unchanged():
    """반대 상태 — 칸 없이 부르면 종전 그대로(밖 줄만, 빈 칸은 줄을 안 만든다)."""
    cli = _load_scope_cli()
    assert cli.parse_args(["issue-scope", "12", "한 줄", "--out", "B"]) == (12, "한 줄\n- 밖: B")
    assert cli.parse_args(["issue-scope", "12", "한 줄", "--run", "  "]) == (12, "한 줄")


def test_scope_cli_rejects_bare_field():
    """값 없는 --run·--avoid 는 usage 로 죽는다 — 뒤 인자를 칸 값으로 삼키지 않는다."""
    cli = _load_scope_cli()
    for flag in ("--run", "--avoid"):
        with pytest.raises(SystemExit):
            cli.parse_args(["issue-scope", "12", "한 줄", flag])

# ── Task 6: 프롬프트 지시 ──────────────────────────────────────────────

def test_followup_block_carries_scope():
    """합격선이 있으면 전문과 --outside 지시가 프롬프트에 실린다."""
    block = issues.followup_block(7, 70, True, scope="A 를 한다\n- 밖: B 는 밖")
    assert _SCOPE_LEAD in block                 # 본문 구획을 가리킨다 — 전문은 본문에 실린다(이슈 #1674)
    assert "A 를 한다" not in block
    assert "--outside" in block
    assert "issue-followup 7" in block


def test_followup_block_without_scope_unchanged():
    """합격선이 없으면 종전 문구 그대로 — 새 번호 지시가 살아 있다."""
    block = issues.followup_block(7, 70, True)
    assert "--outside" not in block
    assert "후속 이슈로 넘긴다" in block


def test_followup_block_next_pan_wins_over_scope():
    """분할 사슬이 이미 있으면 그쪽이 더 구체적이라 우선한다."""
    block = issues.followup_block(7, 70, True, next_pan=9, scope="A\n- 밖: B")
    assert "다음 판 #9" in block
    assert "--outside" not in block


# ── 그물 보강: 호출부·라우트를 지나가며 잰다 ────────────────────────────
#
# 위 Task 1~6 그물은 순수 함수(`followup_block`·`parse_issue_path`)만 재서,
# **그 함수를 부르는 자리**가 인자를 빠뜨려도 초록이었다. 변이 주입 실측
# (2026-09-10): `_auto_launch`·`handle_session_launch` 의 `scope=` 인자를
# 지워도 4404 passed 0 failed, `console.py` 의 scope 분기·handoff 쿼리 전달은
# 아예 한 줄도 안 돌았다. 아래 다섯은 그 네 구멍을 막는다 — `helpers.LiveConsole`
# 의 docstring 이 이미 이름 붙여 둔 실패 모드다("라우트가 인자를 빠뜨려도
# 초록이다").

import preflight  # noqa: E402
import urllib.error  # noqa: E402
import urllib.parse  # noqa: E402
import urllib.request  # noqa: E402

from helpers import LiveConsole  # noqa: E402

# 프롬프트 꼬리의 합격선 절 머리말 — `followup_block` 의 scope 갈래에만 있다.
# 본문 통짜 검사로는 못 가른다: 합격선 구획은 **이슈 본문 안**에 살아
# `session_prompt(row)` 가 이미 같은 글자를 싣는다(그래서 "합격선 글이 프롬프트에
# 있다" 는 인자를 지워도 참이다). 이 머리말 뒤에 붙는 글로 재야 꼬리를 잰다.
_SCOPE_LEAD = "## 이 판을 끝내는 법 (합격선은 위 이슈 본문의 「## 합격선」 구획)"
_SCOPE_TEXT = "A 를 한다\n- 밖: B 는 밖"


def _prompt_scope_tail(prompt):
    """합격선 갈래 꼬리가 가리키는 본문 구획 글(없으면 '') — 꼬리는 구획을 가리키기만 하고 전문은 꼬리 앞 본문에
    실린다(이슈 #1674). 꼬리 머리말이 없으면 갈래를 못 탄 것이라 ''."""
    head, lead, _tail = prompt.partition(_SCOPE_LEAD)
    return issues.scope_section(head) if lead else ""


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _raw_post(c, path, body, token="tok"):
    """헤더 토큰 + raw 본문 POST — (status, 평문). 4xx 도 예외 없이 돌려준다.

    `LiveConsole.post` 는 폼 인코딩이라 CLI 평문 계약 경로(raw 본문)를 못 탄다."""
    req = urllib.request.Request(
        c.base + path, data=body.encode("utf-8"), method="POST",
        headers={"X-Watchdog-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


def test_auto_launch_prompt_carries_scope(tmp_path, monkeypatch,
                                          _isolate_dispatch_run_claude):
    """자동 이어발사가 뜨는 프롬프트에 합격선 전문이 실린다.

    없으면: `_auto_launch` 의 `scope=` 인자를 지워도 스위트가 초록이라, 사슬을
    타고 뜬 세션만 합격선을 못 보고 잔여마다 새 번호를 딴다(이 판의 목적이
    통째로 무효다)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    monkeypatch.setattr(issues, "live_sessions_of", lambda *a, **k: [])
    monkeypatch.setattr(issues, "_launch_agents",
                        lambda: {"x": {"state": "working", "pid": "1"}})
    line = issues._auto_launch(conn, iid, {})
    conn.close()
    assert not line.startswith("launch-blocked"), line
    prompt = _isolate_dispatch_run_claude[0][0][0]
    assert _prompt_scope_tail(prompt).startswith(_SCOPE_TEXT)
    assert "--outside" in prompt


def test_manual_launch_prompt_carries_scope(tmp_path, monkeypatch,
                                            _isolate_dispatch_run_claude):
    """사람 발사 폼(이슈 상세)의 수동 발사도 같다 — 프롬프트 꼬리에 합격선 전문이 실린다.

    없으면: `handle_session_launch` 의 `scope=` 인자를 지워도 초록이라, 사람이
    관제소에서 직접 띄운 세션만 종전 지시("후속 이슈로 넘긴다")를 받는다 —
    발사 문이 둘인데 그물은 하나만 지키는 꼴이다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("본문", _SCOPE_TEXT))
    conn.close()
    code, _page, loc = issues.handle_session_launch(
        iid, _form(token="T", pf_force="1"))
    assert code == 200 and loc.startswith(f"/issues/{iid}")
    prompt = _isolate_dispatch_run_claude[0][0][0]
    assert _prompt_scope_tail(prompt).startswith(_SCOPE_TEXT)
    assert "--outside" in prompt


def test_scope_route_records_through_live_console(tmp_path, monkeypatch):
    """`POST /issues/<id>/scope` 가 라우트를 **지나** 본문에 합격선을 박는다.

    없으면: `handle_scope_api` 단위 테스트와 허용목록 단위 테스트는 초록인데
    `do_POST` 의 scope 분기(토큰 검사·짧은 읽기 400·핸들러 호출)는 한 줄도 안
    돈다 — 허용목록에서 "scope" 를 빼도, 분기를 통째로 지워도 초록이다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    conn = tracker.connect()
    iid = _mkissue(conn, body="원래 본문")
    conn.close()
    with LiveConsole() as c:
        code, text = _raw_post(c, f"/issues/{iid}/scope", _SCOPE_TEXT)
    assert code == 200
    assert text.splitlines()[0] == \
        f"scope #{iid} — {issues.OPS_SVC_BASE}/issues/{iid}"
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    assert issues.scope_section(row["body"]) == _SCOPE_TEXT
    assert "원래 본문" in row["body"]


def test_scope_route_rejects_wrong_token(tmp_path, monkeypatch):
    """토큰이 틀리면 403 이고 본문은 손대지 않는다.

    없으면: 이 경로의 토큰 검사를 지워도 초록이다 — 합격선은 이번 판의 경계
    선언이라, 아무나 쓸 수 있으면 경계가 경계가 아니다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    conn = tracker.connect()
    iid = _mkissue(conn, body="원래 본문")
    conn.close()
    with LiveConsole() as c:
        code, _text = _raw_post(c, f"/issues/{iid}/scope", _SCOPE_TEXT,
                                token="wrong-tok")
    assert code == 403
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    assert issues.has_scope(row["body"]) is False


def test_handoff_route_carries_outside_and_bg(tmp_path, monkeypatch):
    """`POST /issues/<id>/handoff` 가 `outside`·`bg` 쿼리를 핸들러로 넘긴다.

    없으면: 라우트가 그 둘 중 하나를 빠뜨려도 초록이다. 실제 결과는 정반대
    갈래다 — `outside` 를 빼면 위치 인자가 밀려 `bg` 값이 '합격선 밖 근거' 로
    읽혀 이어붙일 잔여가 새 번호를 따고, 반대로 진짜 별건은 같은 이슈에
    묻힌다. `bg` 를 빼면 이어달리기가 자기 세션을 라이브 가드로 보고 스스로
    막는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    seen = []
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **k: seen.append(k) or "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    # 이어달리기도 `auto_next` 게이트를 탄다(독립 리뷰 I2) — 발사분이 없으면
    # `_auto_launch` 까지 못 가서 이 테스트가 재려는 `caller` 전달을 못 잰다.
    tracker.add_session(conn, iid, "t", auto_next=1)
    conn.close()
    # 한글 값은 반드시 urlencode 를 지난다 — 날 것으로 붙이면 HTTP 클라이언트가
    # 요청줄을 latin-1 로 못 싣고 죽는다(그 죽음은 라우트 검증이 아니다).
    inside = urllib.parse.urlencode({"title": "합격선 안 잔여",
                                     "bg": "cafebabe"})
    outside = urllib.parse.urlencode({"title": "합격선 밖 별건",
                                      "outside": "B 영역이라 밖"})
    with LiveConsole() as c:
        code, text = _raw_post(c, f"/issues/{iid}/handoff?{inside}", "상세")
        code2, text2 = _raw_post(c, f"/issues/{iid}/handoff?{outside}", "상세")
    assert code == 200
    assert text.splitlines()[0] == \
        f"continue #{iid} — {issues.OPS_SVC_BASE}/issues/{iid}"
    assert seen and seen[0].get("caller") == "cafebabe"
    assert seen[0].get("lease_kind") == "continue"      # 이어달리기만 인계 잠금을 남긴다(#841)
    assert code2 == 200
    assert text2.splitlines()[0].startswith("followup #")


# ── 머지 전 독립 리뷰 수리(C1·I1·I2·I3·I4·I5·M2) ─────────────────────────
#
# 리뷰가 짚은 여섯은 전부 **결정 지점**이라, 반대 상태도 같이 잰다(양 상태
# 매트릭스). 고친 갈래만 재면 정반대 회귀를 못 본다.

import verdict as _verdict  # noqa: E402


def _judge_session(conn, iid, created="2026-09-10T10:00:00"):
    """판정할 회차 한 줄 — test_verdict._session 과 같은 꼴(발사 옵션 없음)."""
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid,"
                 " created, bg_id) VALUES (?,?,?,?,?)",
                 (iid, "t", "", created, "bgbgbgbg"))
    conn.commit()
    return conn.execute("SELECT id FROM issue_session WHERE issue_id=?"
                        " ORDER BY id DESC LIMIT 1", (iid,)).fetchone()[0]


def _continue_setup(tmp_path, monkeypatch, rounds=1, auto_next=1):
    """합격선 이슈 + 발사분 rounds 개. `_auto_launch` 호출을 담는 목록을 돌려준다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    seen = []
    monkeypatch.setattr(
        issues, "_auto_launch",
        lambda conn, iid, last, **k: seen.append(last) or "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    for _ in range(rounds):
        tracker.add_session(conn, iid, "t", auto_next=auto_next)
    conn.close()
    return iid, seen


# ── C1: 판정 '다시' 가 이어달리기 응답을 못 읽어 500 ────────────────────

def test_verdict_again_on_scope_issue_redirects_to_same_issue(
        tmp_path, monkeypatch):
    """합격선 이슈의 `판정: 다시` 는 그 이슈로 302 다 — 500 이 아니다.

    없으면: 이어붙이기는 성공했는데 화면은 "후속을 못 만들었다 … 수동으로
    후속을 만들어라" 를 띄운다. 그 말을 따른 사람이 같은 작업에 두 번째
    세션을 띄우는 것이 `handle_verdict` 가 애초에 막으려던 중복이다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    sid = _judge_session(conn, iid)
    before = _count_issues(conn)
    conn.close()
    code, _page, loc = _verdict.handle_verdict(
        sid, {"verdict": ["again"], "note": ["증적이 없다"]})
    assert code == 302, f"302 가 아니다: {code}"
    assert loc == f"/issues/{iid}"
    conn = tracker.connect()
    assert _count_issues(conn) == before      # 새 번호를 안 땄다
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert any("[잔여]" in t for t in logs)


# ── I1: issue-scope 를 부르라고 말하는 자리 ─────────────────────────────

def test_session_prompt_tells_session_to_record_scope(tmp_path, monkeypatch):
    """발사 프롬프트가 합격선 기록 명령을 싣는다(독립 리뷰 I1).

    없으면: `issue-scope` 는 문서·docstring 에만 살고 아무 프롬프트도 부르라
    하지 않는다 — 어떤 이슈에도 합격선 구획이 안 생겨 이 판이 통째로
    잠든다(이어달리기가 영영 안 켜진다)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn, body="합격선 없는 본문")
    row = tracker.get(conn, iid)
    conn.close()
    import prompt_pieces   # 세션이 받는 꼴 — 실행기가 채운다(이슈 #1153)
    p = prompt_pieces.fill_machine(issues.session_prompt(row))
    assert f"bin/issue-scope {iid}" in p
    assert "--out" in p


def test_scope_instruction_stays_conditional_without_scope(
        tmp_path, monkeypatch):
    """합격선 없는 이슈의 프롬프트도 오해를 안 만든다(역회귀).

    지시는 '승인받았으면' 조건부라 합격선이 없는 판에 "이미 있다" 는 인상을
    주지 않고, 후속 갈래 문구는 종전 그대로다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn, body="합격선 없는 본문")
    row = tracker.get(conn, iid)
    conn.close()
    p = issues.session_prompt(row)
    assert "승인받았으면" in p
    assert issues.has_scope(row["body"]) is False
    tail = issues.followup_block(iid, 70, True)
    assert "후속 이슈로 넘긴다" in tail and "--outside" not in tail


# ── I2 뒤집음(이슈 #1481): 이어달리기는 auto_next 를 안 본다 ─────────────

def test_continue_launches_even_when_auto_next_off(tmp_path, monkeypatch):
    """발사분의 자동 이어발사가 꺼져 있어도 다음 회차가 뜬다(이슈 #1481).

    독립 리뷰 I2 의 「끈 값을 이어달리기도 따른다」를 사용자 지시
    (2026-11-04 「세션이 알아서 다음 회차 띄우면 돼」)로 뒤집었다. 없으면:
    꺼진 발사분 뒤 세션이 「관제소에서 발사해 달라」고 사람에게 넘긴다."""
    iid, seen = _continue_setup(tmp_path, monkeypatch, auto_next=0)
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert text.splitlines()[0] == \
        f"continue #{iid} — {issues.OPS_SVC_BASE}/issues/{iid}"
    assert len(seen) == 1
    assert "미발사" not in text
    assert "launched · zzzz" in text
    assert "이 이슈는 닫지 마라" in text


def test_continue_without_any_launch_row_still_launches(
        tmp_path, monkeypatch):
    """발사분이 아예 없어도(붙인 세션만) 이어 뜬다 — 발사 여부가 발사분 값을
    안 보므로 #378 의 「스키마 기본값을 발사 의사로 읽지 않는다」는 더
    걸리지 않는다. 옵션 승계만 `last` 로 떨어진다."""
    iid, seen = _continue_setup(tmp_path, monkeypatch, rounds=0)
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert len(seen) == 1
    assert "미발사" not in text


def test_continue_launches_when_auto_next_on(tmp_path, monkeypatch):
    """켜져 있을 때도 그대로 이어 뜬다."""
    iid, seen = _continue_setup(tmp_path, monkeypatch, auto_next=1)
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert len(seen) == 1
    assert "미발사" not in text
    assert "launched · zzzz" in text


# ── I3: 폭주 백스톱이 이어달리기엔 안 걸렸다 ────────────────────────────

def test_continue_backstop_counts_rounds_not_chain(tmp_path, monkeypatch):
    """회차가 MAX_AUTO_CHAIN 에 닿으면 발사를 접는다(독립 리뷰 I3).

    없으면: `_auto_launch` 의 백스톱은 사슬 길이인데 이어붙이기는 같은 id 로
    부르니 사슬이 안 자란다 — 실측 16회 연속 이어달리기에 사슬 길이 1,
    발사 16회, launch-skipped 0. 번호는 안 늘어도 세션은 끝없이 뜬다."""
    iid, seen = _continue_setup(tmp_path, monkeypatch,
                                rounds=issues.MAX_AUTO_CHAIN)
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert f"launch-skipped: 회차가 {issues.MAX_AUTO_CHAIN}회" in text
    assert seen == []
    assert "이 이슈는 닫지 마라" in text


def test_continue_launches_below_backstop(tmp_path, monkeypatch):
    """역회귀 — 상한 아래에선 종전대로 이어 뜬다."""
    iid, seen = _continue_setup(tmp_path, monkeypatch,
                                rounds=issues.MAX_AUTO_CHAIN - 1)
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert "launch-skipped" not in text
    assert len(seen) == 1


# ── I4: --body/--body-file 이 조용히 버려졌다 ───────────────────────────

def _prompt_of(iid):
    conn = tracker.connect()
    try:
        return issues.session_prompt(tracker.get(conn, iid))
    finally:
        conn.close()


def test_continue_body_reaches_next_round_prompt(tmp_path, monkeypatch):
    """`--body-file` 로 온 잔여 전문이 **다음 회차 프롬프트**에 닿는다(I4).

    없으면: 이어붙이기는 새 이슈 body 가 없어 본문이 어디에도 안 남는다 —
    종전 갈래(후속 이슈 본문으로 전문이 실림)보다 인계 정보가 **적어진다**.
    로그 행이 생겼다는 것만 재면 부족하다: `_logs_block` 창(최근 10행) 밖으로
    밀리면 행은 있는데 프롬프트엔 안 실린다."""
    iid, _seen = _continue_setup(tmp_path, monkeypatch)
    body = ("남은 것 셋:\n- 첫째는 회귀 확인이다\n- 둘째는 그물 보강이다\n"
            "- 셋째는 배포 뒤 라이브 검증이다")
    code, _text = issues.handle_handoff_api(iid, "잔여", body)
    assert code == 200
    p = _prompt_of(iid)
    assert "[잔여 본문]" in p
    for frag in ("첫째는 회귀 확인이다", "둘째는 그물 보강이다",
                 "셋째는 배포 뒤 라이브 검증이다"):
        assert frag in p, f"다음 회차 프롬프트에 안 닿았다: {frag}"


def test_continue_body_survives_the_logs_block_window(tmp_path, monkeypatch):
    """이어붙이기는 회차마다 2행이라 창(10행)이 최근 5회차를 문다 — **바로
    다음 회차**는 항상 이번 쌍을 본다. 두 회차를 이어붙여도 최신 본문이 산다."""
    iid, _seen = _continue_setup(tmp_path, monkeypatch)
    assert issues.handle_handoff_api(iid, "1회차", "첫 회차 인계문이다")[0] == 200
    assert issues.handle_handoff_api(iid, "2회차", "둘째 회차 인계문이다")[0] == 200
    p = _prompt_of(iid)
    assert "둘째 회차 인계문이다" in p
    assert "첫 회차 인계문이다" in p


def test_continue_body_over_cap_is_cut_and_says_so(tmp_path, monkeypatch):
    """상한을 넘으면 자르되 **잘랐다고 적는다** — 조용히 잘린 잔여 목록이
    '기록됨'과 함께 남는 것이 ESQD-141 의 얼굴이다."""
    iid, _seen = _continue_setup(tmp_path, monkeypatch)
    body = "머리표식" + "가" * issues.CONTINUE_BODY_MAX + "꼬리표식"
    code, _text = issues.handle_handoff_api(iid, "잔여", body)
    assert code == 200
    p = _prompt_of(iid)
    assert "머리표식" in p
    assert "꼬리표식" not in p
    assert "…(잘림 8자" in p


def test_continue_empty_body_logs_no_extra_row(tmp_path, monkeypatch):
    """본문이 비면 `[잔여 본문]` 행을 안 남긴다 — 빈 행은 창만 먹는다."""
    iid, _seen = _continue_setup(tmp_path, monkeypatch)
    assert issues.handle_handoff_api(iid, "제목만", "   ")[0] == 200
    conn = tracker.connect()
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert any(t.startswith("[잔여] 제목만") for t in logs)
    assert not any(t.startswith("[잔여 본문]") for t in logs)


# ── I5: 프롬프트가 --wait-merge 를 두고 자기모순 ────────────────────────

def test_followup_block_scope_warns_wait_merge_mints_number():
    """scope 갈래가 `--wait-merge` 는 이어붙이기가 아님을 말한다(독립 리뷰 I5).

    없으면: 같은 프롬프트가 "새 이슈를 만들지 마라" 와 "코드 후속은
    `--wait-merge`" 를 나란히 말한다 — 이 판이 겨냥한 사슬 대부분이 코드
    작업이라 세션이 정확히 그 모순에 부딪힌다."""
    block = issues.followup_block(7, 70, True, scope=_SCOPE_TEXT)
    assert "달면 이어붙지 않고 새 번호가 생긴다" in block
    assert "깃발 없이 이어붙이고" in block


def test_followup_block_scope_says_wait_push_continues_same_issue():
    """scope 갈래의 `--wait-push` 는 같은 이슈에 잇는다(이슈 #1674 재읽기).

    `handle_handoff_api` 는 합격선이 있으면 `--wait-merge` 만 새 번호로 보내고 `--wait-push` 는
    `_handoff_continue` 로 잇는다. 없으면: 꼬리가 두 깃발을 한데 「새 번호가 생긴다」로 묶어, push 뒤
    확인할 합격선 안 잔여에 세션이 `--outside` 를 붙여 판을 쪼갠다."""
    block = issues.followup_block(7, 70, True, scope=_SCOPE_TEXT)
    assert "`--wait-push` 다 — 합격선 안이면 같은 이슈에 이어붙고" in block
    assert "`--wait-merge`·`--wait-push` 는" not in block
    assert "merge-request 를 먼저 등록한 뒤에** `--wait-merge`" in block


def test_followup_block_without_scope_has_no_wait_merge_warning():
    """역회귀 — 합격선이 없으면 그 경고가 낄 자리가 아니다(종전 문구 유지)."""
    assert "이어붙지 않고 새 번호가 생긴다" not in issues.followup_block(7, 70, True)


# ── M2: 발사 옵션은 붙인 세션이 아니라 발사분에서 온다 ──────────────────

def test_continue_options_come_from_launch_row_not_newer_attach(
        tmp_path, monkeypatch):
    """이어달리기가 `_auto_launch` 에 넘기는 옵션은 **발사분**의 것이다(#378).

    없으면: `last_launch or last` 를 `last` 로 바꿔도 스위트가 초록이다.
    붙인 세션이 최신 행이면 auto_next·skip_perms·notify·model·effort 가 전부
    스키마 기본값이라, 사슬 중간에서 위험 플래그와 알림이 조용히 꺼진다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    seen = []
    monkeypatch.setattr(
        issues, "_auto_launch",
        lambda conn, iid, last, **k: seen.append(last) or "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    tracker.add_session(conn, iid, "발사분", bg_id="11111111", auto_next=1,
                        ctx_max=55, model="opus", effort="high",
                        skip_perms=1, notify=1)
    # 붙인 세션이 **더 새것**이다(created 가 뒤) — sessions_for 는 created DESC
    # 라 이 행이 sess[0] 가 된다.
    assert tracker.attach_session(
        conn, iid, "22222222",
        {"name": "손으로 띄운 세션", "started": "2099-01-01T00:00:00"}) is not None
    assert tracker.sessions_for(conn, iid)[0]["origin"] == "attach"
    conn.close()
    code, _text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert seen, "이어달리기가 발사까지 못 갔다"
    got = seen[0]
    assert got["origin"] == "launch"
    assert (got["auto_next"], got["skip_perms"], got["notify"]) == (1, 1, 1)
    assert (got["ctx_max"], got["model"], got["effort"]) == (55, "opus", "high")


# ── 재리뷰 수리(NEW-1 ~ NEW-5) ──────────────────────────────────────────
#
# 앞 수리가 기능을 **깨웠기 때문에** 닿게 된 결함들이다. 여기 그물도 전부
# 양 상태로 짠다 — 고친 갈래만 재면 안전 하락(합격선 없는 이슈는 종전 그대로)
# 이 조용히 깨진 걸 못 본다.

import shlex  # noqa: E402


# ── NEW-1: 재해석이 원 이슈만 닫고 대체 이슈를 못 만들었다 ──────────────

def _reinterpret_followup_argv(prompt, title, body_path):
    """재해석 프롬프트의 `issue-followup` 줄을 실제 argv 로 만든다.

    세션이 자리표(`<새 제목>`·`<file>`)를 채워 셸에 치는 그 상태를 그대로
    흉내낸다 — 프롬프트 글자만 grep 하면 "명령에 `--replace` 가 있다" 는 참인데
    **그 명령이 새 번호를 따는지**는 안 재게 된다."""
    line = next(l for l in prompt.splitlines() if "bin/issue-followup" in l)
    return [a.replace("<새 제목>", title).replace("/tmp/watchdog-redo.md", body_path)
            for a in shlex.split(line.strip())]


def _run_reinterpret_followup(tmp_path, iid, title="다시 쓴 제목"):
    """재해석 프롬프트가 시킨 그대로 후속 등록까지 태우고 (code, text)."""
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    conn.close()
    path = str(tmp_path / "newbody.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write("## 배경\n원 이슈 재해석\n\n## 할 일\n- [ ] 하나\n")
    import prompt_pieces   # 세션이 받는 꼴 — 실행기가 채운다(이슈 #1153)
    argv = _reinterpret_followup_argv(prompt_pieces.fill_machine(issues.reinterpret_prompt(row)),
                                      title, path)
    cli = _load_followup_cli()
    argv, replace = cli.split_replace(argv)     # 새 번호로 갈아탐(이슈 #1799) — 재해석은 `--outside` 가 아니다
    parsed = cli.parse_args(argv)
    assert parsed[0] == iid, f"이슈 번호가 안 맞다: {parsed[0]}"
    return issues.handle_handoff_api(
        parsed[0], parsed[1], parsed[2], launch=parsed[3],
        wait_push=parsed[4], wait_merge=parsed[5], outside=parsed[6], replace=replace)


def test_reinterpret_mints_new_number_on_scope_issue(tmp_path, monkeypatch):
    """합격선 이슈의 재해석도 **새 번호**를 딴다(재리뷰 NEW-1).

    없으면: 응답이 `continue #<원본>` 이라 프롬프트의 `followup #<NEW>` 파서가
    빈손이 되고, 대체 이슈는 안 생긴 채 3단계가 원 이슈를 닫는다 — 다시 쓴
    본문은 잘린 로그 한 줄로만 남는다. 재해석은 정의상 '닫고 새 번호로
    갈아타기'라 이어붙이기 갈래에 들어가면 안 된다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    before = _count_issues(conn)
    conn.close()
    code, text = _run_reinterpret_followup(tmp_path, iid)
    assert code == 200
    first = text.splitlines()[0]
    assert first.startswith("followup #"), f"새 번호를 안 땄다: {first}"
    assert not first.startswith("continue #")
    conn = tracker.connect()
    assert _count_issues(conn) == before + 1
    new_id = int(first.split("#", 1)[1].split()[0])
    assert "원 이슈 재해석" in tracker.get(conn, new_id)["body"]
    conn.close()


def test_reinterpret_without_scope_is_unchanged(tmp_path, monkeypatch):
    """역회귀 — 합격선 없는 이슈의 재해석은 종전 그대로 새 번호를 딴다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body="합격선 없는 본문")
    before = _count_issues(conn)
    conn.close()
    code, text = _run_reinterpret_followup(tmp_path, iid)
    assert code == 200
    assert text.splitlines()[0].startswith("followup #")
    conn = tracker.connect()
    assert _count_issues(conn) == before + 1
    conn.close()


# ── NEW-2: 지시가 승인받은 합격선을 2회차에 덮어쓰게 뒀다 ───────────────

def test_scope_instruction_absent_when_issue_already_has_scope(
        tmp_path, monkeypatch):
    """이미 합격선이 있으면 '기록하라' 지시를 안 싣는다(재리뷰 NEW-2).

    없으면: `apply_scope` 는 재호출을 덮어쓰므로 무인 2회차 세션이 사용자가
    승인한 경계를 조용히 갈아치운다 — 새 번호냐 이어붙이기냐의 유일한
    근거가 그 구획이다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    row = tracker.get(conn, iid)
    conn.close()
    p = issues.session_prompt(row)
    assert f"bin/issue-scope {iid}" not in p, "승인분을 덮어쓰라고 시킨다"
    assert "로 기록하라" not in p
    assert "고객 실행 조건" not in p      # 두 칸 지시도 같이 빠진다(이슈 #1477 리뷰 Minor)
    # 경계 자체는 그대로 실린다 — 뺀 것은 '기록하라' 지시뿐이다.
    assert "A 를 한다" in p and "- 밖: B 는 밖" in p


# ── NEW-3: 판정 갈래가 창을 상투구로 채웠다 ─────────────────────────────

def _judge_again(iid, note, created="2026-09-10T10:00:00"):
    conn = tracker.connect()
    sid = _judge_session(conn, iid, created=created)
    conn.close()
    return _verdict.handle_verdict(sid, {"verdict": ["again"], "note": [note]})


def test_verdict_again_without_note_adds_no_body_row(tmp_path, monkeypatch):
    """메모 없는 `다시` 는 `[잔여 본문]` 행을 안 남긴다(재리뷰 NEW-3).

    없으면: 회차마다 내용 0인 `[잔여 본문] 판정: 다시` 가 쌓여 `_logs_block`
    10행 창을 상투구로 채운다 — 5회차면 창이 통째로 `[다시] <제목>` 과
    `판정: 다시` 뿐이라 진짜 `[결정 필요]`·`[기본값 적용]` 행이 밀려난다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    conn.close()
    for i in range(3):
        code, _page, loc = _judge_again(iid, "", created=f"2026-09-10T1{i}:00:00")
        assert (code, loc) == (302, f"/issues/{iid}")
    conn = tracker.connect()
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert sum(1 for t in logs if t.startswith("[잔여]")) == 3
    assert not any(t.startswith("[잔여 본문]") for t in logs), logs
    assert "판정: 다시" not in _prompt_of(iid)


def test_verdict_again_with_note_still_records_it(tmp_path, monkeypatch):
    """역회귀 — 사람이 적은 메모는 그대로 잔여 본문으로 남는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("", _SCOPE_TEXT))
    conn.close()
    code, _page, loc = _judge_again(iid, "증적이 없다 — 게이트 출력을 붙여라")
    assert (code, loc) == (302, f"/issues/{iid}")
    conn = tracker.connect()
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert any(t.startswith("[잔여 본문] 증적이 없다") for t in logs), logs
    assert "게이트 출력을 붙여라" in _prompt_of(iid)


def test_verdict_again_without_scope_keeps_default_body(tmp_path, monkeypatch):
    """역회귀 — 합격선 없는 이슈는 종전대로 새 번호 + 기본 본문이다.

    메모 없는 `다시` 로 만든 후속의 본문이 비면 후속에 아무 글이 없다 —
    그래서 기본값은 죽이지 않고 '새 번호를 딸 때만' 쓰는 자리로 옮겼다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body="합격선 없는 본문")
    before = _count_issues(conn)
    conn.close()
    code, _page, loc = _judge_again(iid, "")
    assert code == 302 and loc != f"/issues/{iid}"
    new_id = int(loc.rsplit("/", 1)[1])
    conn = tracker.connect()
    assert _count_issues(conn) == before + 1
    assert tracker.get(conn, new_id)["body"] == "판정: 다시"
    conn.close()


def test_handoff_body_default_is_not_used_by_the_cli_path(tmp_path, monkeypatch):
    """역회귀 — `body_default` 를 안 넘기는 호출자(CLI)는 종전대로 빈 본문이다.

    기본값을 `tracker.create` 자리에 **무조건** 박으면 `bin/issue-followup` 이
    만든 후속에도 판정 어휘가 붙는다 — 그 이슈는 판정에서 온 게 아니다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    conn = tracker.connect()
    iid = _mkissue(conn, body="합격선 없는 본문")
    conn.close()
    code, text = issues.handle_handoff_api(iid, "본문 없는 후속", "")
    assert code == 200
    new_id = int(text.splitlines()[0].split("#", 1)[1].split()[0])
    conn = tracker.connect()
    assert tracker.get(conn, new_id)["body"] == ""
    conn.close()


# ── NEW-4: --wait-push × 본문이 안 재어졌다 ─────────────────────────────

def test_continue_wait_push_records_body_for_next_round(tmp_path, monkeypatch):
    """`--wait-push` 로 멈춘 회차도 잔여 본문을 남긴다(재리뷰 NEW-4).

    없으면: `_log_continue_body` 를 `if do_push:` 조기 반환 **아래**로 내려도
    스위트가 초록이다(변이 실측). 종전 갈래는 후속 이슈 본문으로 전문을
    날랐고 `followup_block` 은 CI 걸린 잔여에 바로 이 옵션을 권한다 — 그
    조합에서만 인계문이 통째로 증발한다."""
    iid, seen = _continue_setup(tmp_path, monkeypatch)
    body = "CI 초록 확인 뒤 남은 것:\n- 배포 스모크 한 판\n- 라이브 재검증"
    code, _text = issues.handle_handoff_api(iid, "CI 뒤 재개", body,
                                            wait_push="1")
    assert code == 200
    assert seen == [], "wait:push 인데 발사했다"
    conn = tracker.connect()
    row = tracker.get(conn, iid)
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    conn.close()
    assert "wait:push" in row["tags"]
    assert any(t.startswith("[잔여 본문] CI 초록 확인 뒤") for t in logs), logs
    p = _prompt_of(iid)
    for frag in ("배포 스모크 한 판", "라이브 재검증"):
        assert frag in p, f"다음 회차 프롬프트에 안 닿았다: {frag}"


# ── NEW-5: 상한이 구조상 못 재는 값이었고, 안내 문구가 거짓이었다 ───────

def test_continue_body_cap_pinned_by_literal_length(tmp_path, monkeypatch):
    """상한 값 자체를 **리터럴 길이**로 못 박는다(재리뷰 NEW-5a).

    없으면: 상한을 6000→60 으로 줄여도 스위트가 초록이다 — 유일한 소비
    테스트가 입력을 `issues.CONTINUE_BODY_MAX` 로 지어 값을 따라 늘어나기
    때문이다. 여기 숫자(9,008자 입력 → 1,008자 잘림)는 상한 8,000 의 사본이다:
    값을 일부러 바꾸면 이 숫자도 같이 바꾸는 것이 계약이다."""
    iid, _seen = _continue_setup(tmp_path, monkeypatch)
    body = "머리표식" + "가" * 9000 + "꼬리표식"          # 9,008자
    assert issues.handle_handoff_api(iid, "잔여", body)[0] == 200
    p = _prompt_of(iid)
    assert "머리표식" in p
    assert "꼬리표식" not in p
    assert "…(잘림 1008자" in p, "상한이 8,000 이 아니다"


def test_continue_body_under_cap_is_untouched(tmp_path, monkeypatch):
    """역회귀 — 상한 아래 본문은 손대지 않고 잘림 안내도 안 붙는다.

    이 숫자(7,008자)도 상한의 사본이다 — 위 테스트와 짝으로 값을 아래위에서
    묶는다."""
    iid, _seen = _continue_setup(tmp_path, monkeypatch)
    body = "머리표식" + "가" * 7000 + "꼬리표식"          # 7,008자
    assert issues.handle_handoff_api(iid, "잔여", body)[0] == 200
    p = _prompt_of(iid)
    assert "머리표식" in p and "꼬리표식" in p
    assert "…(잘림" not in p


def test_truncation_notice_does_not_promise_a_recoverable_original(
        tmp_path, monkeypatch):
    """잘림 안내는 **없는 원본**을 가리키지 않는다(재리뷰 NEW-5b).

    없으면: 안내가 "전문은 이 회차 세션이 쥔 원본" 이라 읽는 쪽이 복구
    경로가 있다고 믿는다 — 다음 회차가 읽을 때 그 세션은 이미 끝났고,
    `add_log` 는 이미 자른 문자열을 저장하며 `_handoff_continue` 는 body 를
    다른 어디에도 안 넘긴다. 뒷부분은 영구히 없다."""
    iid, _seen = _continue_setup(tmp_path, monkeypatch)
    assert issues.handle_handoff_api(
        iid, "잔여", "머리표식" + "가" * 9000)[0] == 200
    p = _prompt_of(iid)
    assert "어디에도 저장되지 않았다" in p
    assert "이 회차 세션이 쥔 원본" not in p, "복구 가능한 척한다"


def test_followup_block_dumps_scope_when_the_prompt_above_lacks_it():
    """꼬리 앞 발사문에 구획이 없으면(사람이 고친 발사문 등) 그때만 꼬리가 전문을 싣는다(이슈 #1674)."""
    block = issues.followup_block(7, 70, True, scope="A 를 한다\n- 밖: B 는 밖", scope_above=False)
    assert "이 절 끝의 합격선 전문" in block and "A 를 한다\n- 밖: B 는 밖" in block
    frag = issues.followup_block(7, 70, True, scope="A 를 한다", fragment_of=3, scope_above=False)
    assert "A 를 한다" in frag


def test_manual_launch_with_an_edited_prompt_still_carries_scope(tmp_path, monkeypatch,
                                                                _isolate_dispatch_run_claude):
    """사람이 본문을 지운 발사문으로 띄워도 세션은 합격선을 본다 — 발사 자리가 구획 유무를 재 넘긴다(이슈 #1674)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    conn = tracker.connect()
    iid = _mkissue(conn, body=issues.apply_scope("본문", _SCOPE_TEXT))
    conn.close()
    code, _page, _loc = issues.handle_session_launch(iid, _form(token="T", pf_force="1", prompt="커스텀 지시"))
    assert code == 200
    prompt = _isolate_dispatch_run_claude[0][0][0]
    assert _SCOPE_TEXT in prompt and "이 절 끝의 합격선 전문" in prompt


def test_followup_block_does_not_hardcode_push_clock():
    """발사문 꼬리에 push 시각을 박지 않는다(이슈 #1674 독립 확인 참고) — 박아 둔 「09:00」 이 스케줄 변경 뒤에도
    남아 틀린 사실이 됐다. 없으면: 다음 스케줄 변경에 같은 오류가 되살아난다."""
    import re
    for kw in ({}, {"scope": _SCOPE_TEXT}):
        block = issues.followup_block(7, 70, True, **kw)
        assert "`--wait-push`" in block
        assert not re.search(r"\d\d:\d\d", block), "push 시각이 꼬리에 박혔다"
        assert "시각은 관제소 설정 화면의 머지 큐 카드" in block


def test_scope_api_warns_on_handwritten_scope_heading(tmp_path, monkeypatch):
    """본문에 손으로 쓴 「## 합격선」이 표지 밖에 있으면 경고한다(이슈 #2006) — 관제소는 표지 구획만 읽어
    손글씨 구획은 이어붙이기에 안 잡히고 정본이 둘이 된다. 표지 구획 자신의 머리(`## 합격선`)는 세지 않는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    conn = tracker.connect()
    hand = _mkissue(conn, body="본문\n\n## 합격선\n손으로 쓴 경계\n")
    clean = _mkissue(conn, body="본문\n코드 `## 합격선` 인용\n    ## 합격선 들여쓴 줄\n```\n## 합격선 펜스 안\n```\n")
    conn.close()
    code, text = issues.handle_scope_api(hand, "A 를 한다\n- 밖: B 는 밖")
    assert code == 200 and issues.HAND_SCOPE_WARN in text
    code, text = issues.handle_scope_api(clean, "A 를 한다\n- 밖: B 는 밖")
    assert code == 200 and issues.HAND_SCOPE_WARN not in text
    # 다시 기록해도 표지 구획 머리는 손글씨로 안 센다.
    code, text = issues.handle_scope_api(clean, "A' 를 한다\n- 밖: B 는 밖")
    assert code == 200 and issues.HAND_SCOPE_WARN not in text
