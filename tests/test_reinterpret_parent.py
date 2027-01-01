"""이슈 #55 — 재해석 등록(once 세션 발사)·부모 이슈 지정.

DB 격리는 conftest 의 autouse fixture(_isolate_tracker_db). 발사 경로 테스트는
dispatch.run_claude 를 반드시 patch 한다 — 안 하면 실제 ssh 를 친다
(test_lineage 와 같은 규율)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import console  # noqa: E402
import dispatch  # noqa: E402
import issue_rel  # noqa: E402
import issues  # noqa: E402
import tracker  # noqa: E402


def _mk(conn, title, parent_id=None, **kw):
    iid = tracker.create(conn, title, parent_id=parent_id, size=kw.pop("size", "M"), **kw)
    assert iid is not None
    return iid


# ---------------------------------------------------------------- tracker


def test_set_parent_and_clear():
    conn = tracker.connect()
    a = _mk(conn, "부모")
    b = _mk(conn, "자식")
    assert tracker.set_parent(conn, b, a) is None
    assert tracker.get(conn, b)["parent_id"] == a
    assert [r["id"] for r in tracker.chain_of(conn, b)] == [a, b]
    assert tracker.set_parent(conn, b, None) is None
    assert tracker.get(conn, b)["parent_id"] is None
    conn.close()


def test_set_parent_rejects_self_missing_and_cycle():
    conn = tracker.connect()
    a = _mk(conn, "시작점")
    b = _mk(conn, "후속", parent_id=a)
    c = _mk(conn, "후속의 후속", parent_id=b)
    assert tracker.set_parent(conn, a, a)          # 자기 자신
    assert tracker.set_parent(conn, a, 9999)       # 없는 부모
    assert tracker.set_parent(conn, 9999, a)       # 없는 이슈
    # 순환: a 의 부모를 자손 c 로 — 거절되고 값도 그대로
    assert tracker.set_parent(conn, a, c)
    assert tracker.get(conn, a)["parent_id"] is None
    conn.close()


def test_parent_candidates_excludes_self_descendants_done():
    conn = tracker.connect()
    a = _mk(conn, "시작점")
    b = _mk(conn, "후속", parent_id=a)
    c = _mk(conn, "자손", parent_id=b)
    other = _mk(conn, "무관")
    done = _mk(conn, "끝난 것")
    tracker.update(conn, done, state="done")
    ids = {r["id"] for r in tracker.parent_candidates(conn, a)}
    assert other in ids
    assert a not in ids          # 자신
    assert b not in ids and c not in ids  # 자손(순환 후보)
    assert done not in ids       # 완료
    conn.close()


def test_parent_candidates_keeps_current_done_parent():
    """현재 부모가 done 이라 목록 밖이면 맨 앞에 끼운다 — 아니면 select 초기값이
    없어 저장 한 번에 부모가 조용히 풀린다."""
    conn = tracker.connect()
    a = _mk(conn, "닫힌 부모")
    b = _mk(conn, "자식", parent_id=a)
    tracker.update(conn, a, state="done")
    cands = tracker.parent_candidates(conn, b)
    assert cands and cands[0]["id"] == a
    conn.close()


# ---------------------------------------------------------------- 재해석 발사


def _patch_launch(monkeypatch, calls, rc=0):
    def fake(prompt, seq, cwd="~", model=None, once=False, **kw):
        calls.append({"prompt": prompt, "seq": seq, "cwd": cwd,
                      "model": model, "once": once})
        return ("name", rc, "out")
    monkeypatch.setattr(dispatch, "run_claude", fake)


def test_reinterpret_prompt_carries_issue_and_cli_contract():
    conn = tracker.connect()
    iid = _mk(conn, "애매한 요청", body="이것저것 해달라")
    tracker.add_log(conn, iid, "방향: B안으로")
    row = tracker.get(conn, iid)
    conn.close()
    p = issues.reinterpret_prompt(row)
    assert "애매한 요청" in p and "이것저것 해달라" in p
    assert "방향: B안으로" in p                     # 결정 로그 주입
    assert f"issue-followup {iid} " in p and "--no-launch" in p
    assert f"issue-close {iid} " in p
    assert "--keep-session" not in p and "--no-report" in p      # once 세션은 이슈에 안 묶여 409 경고만 난다(이슈 #20842)
    assert "--end 인계" in p          # 이슈 #703 — 종료 유형 게이트 필수
    assert "배경" in p and "할 일" in p and "합격선" in p


def _fragment_of_a_coord_issue(conn, **kw):
    """조정 이슈 밑의 조각 — (조정 이슈 번호, 조각 번호)."""
    cid = _mk(conn, "큰 일", size="L", tags="조정")
    return cid, _mk(conn, "조각", parent_id=cid, size="S", **kw)


def _bin(name):
    """`bin/` 의 확장자 없는 CLI 를 모듈로 싣는다 — 프롬프트가 가르친 명령 줄을 진짜 파서에 넣는다."""
    import importlib.machinery
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", name)
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_") + "_cli", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def test_reinterpret_prompt_of_a_fragment_sends_the_replacement_through_a_finding_line():
    """조각의 `issue-followup` 은 어느 갈래로도 관제소가 409 로 거절한다(이슈 #883) — 재해석 프롬프트가 그 명령(`--replace`)을
    시키면 세션이 대체 이슈를 못 만든 채 원 이슈만 닫는다. 조각이면 조정 이슈 로그의 발견 줄이 대체의 길이다: 그 줄이 발견
    사건이 되어 이슈 조정자가 새 조각으로 띄운다(`coord.FINDING_RE`). 원 이슈를 닫는 3단계와 알림 4단계도 없는 새 번호
    대신 조정 이슈를 가리킨다."""
    import re
    import shlex
    import coord
    conn = tracker.connect()
    cid, fid = _fragment_of_a_coord_issue(conn, body="이것저것 해달라")
    row = tracker.get(conn, fid)
    conn.close()
    import prompt_pieces   # 세션이 받는 꼴 — 실행기가 채운다(이슈 #1153)
    p = prompt_pieces.fill_machine(issues.reinterpret_prompt(row))
    assert "이것저것 해달라" in p                              # 이슈 전문은 그대로 싣는다
    # 명령으로는 안 싣는다 — 거절된다는 설명에만 이름이 나온다
    assert "bin/issue-followup" not in p and "--outside" not in p and "--replace" not in p and "<NEW>" not in p
    # 발견 줄 — 자리표시를 채운 줄이 발견 정규식에 읽힌다
    m = re.search(r'bin/issue-log %d "([^"]+)"' % cid, p)
    assert m, "조각 재해석 프롬프트에 조정 이슈로 남기는 issue-log 명령이 없다"
    got = coord.FINDING_RE.match(re.sub(r"<[^>]+>", "채움", m.group(1)))
    assert got and (got.group(1), got.group(2)) == (str(fid), "채움 — 채움")
    # 3단계 — 원 이슈를 닫는 줄이 진짜 issue-close 파서에 읽힌다
    close = next(ln for ln in p.splitlines() if "bin/issue-close" in ln)
    cli = _bin("issue-close")
    to, argv = cli.pop_to(shlex.split(close.strip())[1:])
    keep, no_report, drop, end, rest = cli.parse_args(argv)
    assert (to, keep, no_report, drop, end) == (str(cid), False, "재해석 재등록", "", "인계")
    assert rest[0] == str(fid) and f"조정 #{cid}" in rest[1]
    # 4단계 — 알림 링크는 없는 새 번호가 아니라 조정 이슈다
    assert f"/issues/{cid}" in p and "/issues/<NEW>" not in p


def test_a_reinterpreted_fragment_has_a_receiver_and_later_the_new_fragment(conn):
    """발사문의 닫기 줄 그대로 닫으면 조정 이슈가 받은 이슈라 목록의 「받은 이슈 모름」이 아니고 경고도 없다(이슈 #20842). 이슈 조정자가
    새 조각을 만든 뒤 적은 `--to` 는 그 번호가 이긴다 — 기다리던 형제의 선행도 그때 새 조각으로 간다."""
    import shlex
    import donefacts
    cid, fid = _fragment_of_a_coord_issue(conn)
    sib = _mk(conn, "형제 조각", parent_id=cid, size="S")
    assert tracker.add_dep(conn, sib, fid) is None
    cli = _bin("issue-close")
    to, argv = cli.pop_to(shlex.split(issues._redo_cmds(tracker.get(conn, fid), "/tmp/x.md")[1])[1:])
    _keep, why, _drop, end, rest = cli.parse_args(argv)
    code, out = issues.handle_close_api(fid, rest[1], no_report=why, end=end, to=to)
    assert code == 200 and "warn:" not in out and "dep-moved" not in out, out
    assert donefacts.unknown_handoffs(conn, tracker.today_str()) == []
    assert [n for n, _via in donefacts.followups(conn, [fid])[fid]] == [cid]
    assert [r["id"] for r in tracker.deps_of(conn, sib)] == [fid]      # 조정 이슈로 옮기면 서로 기다린다
    new = _mk(conn, "새 조각", parent_id=cid, size="S")
    code, out = issues.handle_close_api(fid, "", end="인계", to=str(new))
    assert code == 200 and f"dep-moved: #{sib} 의 선행 #{fid} → #{new}" in out, out
    assert [r["id"] for r in tracker.deps_of(conn, sib)] == [new]


def test_reinterpret_prompt_of_a_non_fragment_keeps_the_followup_path():
    """반대 상태 — 조각이 아닌 이슈(일반 이슈, 일반 이슈의 자식, 조각의 자식)는 종전대로 새 번호를 딴다. 조각 판정은 직접
    부모의 조정 태그뿐이라 조각의 자식은 조각이 아니다."""
    conn = tracker.connect()
    cid, fid = _fragment_of_a_coord_issue(conn)
    plain = _mk(conn, "일반")
    kid_of_plain = _mk(conn, "일반의 후속", parent_id=plain)
    kid_of_fragment = _mk(conn, "조각의 후속", parent_id=fid)
    rows = [tracker.get(conn, i) for i in (plain, kid_of_plain, kid_of_fragment)]
    conn.close()
    for row in rows:
        p = issues.reinterpret_prompt(row)
        # `--replace` 다(이슈 #1799) — `--outside` 면 대체 이슈가 판 밖 후속이 되어 원 이슈의 다음 판·결정 이월에서 빠진다
        assert f'issue-followup {row["id"]} "<새 제목>" --body-file /tmp/watchdog-redo.md --no-launch --replace' in p, row["id"]
        assert "--outside \"" not in p, row["id"]
        assert "<NEW>" in p and "[조각 #" not in p and "발견]" not in p, row["id"]


def test_launch_reinterpret_of_a_fragment_dispatches_the_finding_prompt(monkeypatch):
    """발사 자리(`_launch_reinterpret`)가 실제로 조각 판본을 보낸다 — 프롬프트 함수만 맞고 발사가 다른 판을 보내는 틈이 없다."""
    calls = []
    _patch_launch(monkeypatch, calls)
    conn = tracker.connect()
    cid, fid = _fragment_of_a_coord_issue(conn)
    assert issues._launch_reinterpret(conn, tracker.get(conn, fid)) is None
    conn.close()
    import prompt_pieces   # 발사 스텁은 실행기 앞이다 — 세션이 받는 꼴로 채워 본다(이슈 #1153)
    sent = prompt_pieces.fill_machine(calls[0]["prompt"])
    assert len(calls) == 1 and "bin/issue-followup" not in sent
    assert f'bin/issue-log {cid} "[조각 #{fid} 발견]' in sent


def test_launch_reinterpret_fires_once_and_logs(monkeypatch):
    calls = []
    _patch_launch(monkeypatch, calls)
    conn = tracker.connect()
    iid = _mk(conn, "다듬을 이슈")
    assert issues._launch_reinterpret(conn, tracker.get(conn, iid)) is None
    assert len(calls) == 1
    assert calls[0]["once"] is True and calls[0]["model"] == "opus"
    logs = tracker.logs(conn, iid)
    assert any(e["text"].startswith("[재해석]") for e in logs)
    conn.close()


def test_launch_reinterpret_guard_blocks_repeat(monkeypatch):
    """연타 = 재해석 이슈 중복. 가드 창 안의 두 번째 발사는 거절되고 dispatch
    호출도 없다."""
    calls = []
    _patch_launch(monkeypatch, calls)
    conn = tracker.connect()
    iid = _mk(conn, "다듬을 이슈")
    assert issues._launch_reinterpret(conn, tracker.get(conn, iid)) is None
    err = issues._launch_reinterpret(conn, tracker.get(conn, iid))
    assert err and "이미" in err
    assert len(calls) == 1
    conn.close()


def test_launch_reinterpret_rejects_done(monkeypatch):
    calls = []
    _patch_launch(monkeypatch, calls)
    conn = tracker.connect()
    iid = _mk(conn, "끝난 이슈")
    tracker.update(conn, iid, state="done")
    err = issues._launch_reinterpret(conn, tracker.get(conn, iid))
    assert err and "완료" in err
    assert not calls
    conn.close()


def test_launch_reinterpret_failure_leaves_no_log(monkeypatch):
    """발사 실패는 사유로 돌아오고 [재해석] 로그가 안 남는다 — 남으면 가드가
    실패한 발사를 '진행 중'으로 오인해 재시도를 10분 막는다."""
    calls = []
    _patch_launch(monkeypatch, calls, rc=1)
    conn = tracker.connect()
    iid = _mk(conn, "다듬을 이슈")
    err = issues._launch_reinterpret(conn, tracker.get(conn, iid))
    assert err and "발사하지 못했다" in err
    assert not any(e["text"].startswith("[재해석]")
                   for e in tracker.logs(conn, iid))
    conn.close()


def test_handle_reinterpret_302_and_alert(monkeypatch):
    calls = []
    _patch_launch(monkeypatch, calls)
    conn = tracker.connect()
    iid = _mk(conn, "다듬을 이슈")
    done = _mk(conn, "끝난 이슈")
    tracker.update(conn, done, state="done")
    conn.close()
    code, _body, loc = issues.handle_reinterpret(iid, {})
    assert (code, loc) == (302, f"/issues/{iid}")
    code, body, _loc = issues.handle_reinterpret(done, {})
    assert code == 200 and "재해석을 시작하지 못했다" in body
    code, _body, _loc = issues.handle_reinterpret(9999, {})
    assert code == 404


def test_handle_create_refine_launches(monkeypatch):
    calls = []
    _patch_launch(monkeypatch, calls)
    code, _b, loc = issues.handle_create(
        {"title": ["대충 적은 한 줄"], "refine": ["1"]})
    assert code == 200 and "added=" in loc
    assert len(calls) == 1 and calls[0]["once"] is True
    # refine 없는 담기는 발사하지 않는다
    code, _b, loc = issues.handle_create({"title": ["그냥 담기"]})
    assert code == 200 and "added=" in loc
    assert len(calls) == 1


def test_handle_create_refine_launch_failure_still_registers(monkeypatch):
    """발사 실패해도 등록은 사실 — 302 로 돌아가고 이슈는 남는다(상세의 재해석
    버튼이 복구 수단)."""
    calls = []
    _patch_launch(monkeypatch, calls, rc=1)
    code, _b, loc = issues.handle_create(
        {"title": ["대충 적은 한 줄"], "refine": ["1"]})
    assert code == 200 and "added=" in loc
    conn = tracker.connect()
    iid = int(loc.split("added=")[1])
    assert tracker.get(conn, iid) is not None
    conn.close()


# ---------------------------------------------------------------- 부모 지정 폼


def test_handle_parent_set_clear_and_log():
    conn = tracker.connect()
    a = _mk(conn, "부모")
    b = _mk(conn, "자식")
    conn.close()
    code, _b, loc = issues.handle_parent(b, {"parent_id": [str(a)]})
    assert (code, loc) == (302, f"/issues/{b}")
    conn = tracker.connect()
    assert tracker.get(conn, b)["parent_id"] == a
    assert any("[계보]" in e["text"] for e in tracker.logs(conn, b))
    n_logs = len(tracker.logs(conn, b))
    conn.close()
    # 같은 값 재저장 — 로그 도배 금지
    code, _b, _loc = issues.handle_parent(b, {"parent_id": [str(a)]})
    assert code == 302
    conn = tracker.connect()
    assert len(tracker.logs(conn, b)) == n_logs
    conn.close()
    # 해제
    code, _b, _loc = issues.handle_parent(b, {"parent_id": [""]})
    assert code == 302
    conn = tracker.connect()
    assert tracker.get(conn, b)["parent_id"] is None
    conn.close()


def test_handle_parent_log_failure_is_not_reported_as_no_change(monkeypatch):
    """set_parent 는 자체 commit 한다 — 직후 add_log 가 writer 경합으로 죽어도
    '아무것도 바뀌지 않았다'(_db_fail)로 접으면 거짓말이다(독립 리뷰 I1).
    지정은 사실대로 302, 로그만 조용히 빠진다."""
    import sqlite3 as _sq
    conn = tracker.connect()
    a = _mk(conn, "부모")
    b = _mk(conn, "자식")
    conn.close()

    def boom(_conn, _iid, _text):
        raise _sq.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "add_log", boom)
    code, _b, loc = issues.handle_parent(b, {"parent_id": [str(a)]})
    assert (code, loc) == (302, f"/issues/{b}")
    conn = tracker.connect()
    assert tracker.get(conn, b)["parent_id"] == a
    conn.close()


def test_handle_parent_rejects_cycle_and_garbage():
    conn = tracker.connect()
    a = _mk(conn, "시작점")
    b = _mk(conn, "후속", parent_id=a)
    conn.close()
    code, body, _loc = issues.handle_parent(a, {"parent_id": [str(b)]})
    assert code == 200 and "부모를 지정하지 못했다" in body
    code, body, _loc = issues.handle_parent(a, {"parent_id": ["²"]})
    assert code == 200 and "부모를 지정하지 못했다" in body
    code, _body, _loc = issues.handle_parent(9999, {"parent_id": [""]})
    assert code == 404


# ---------------------------------------------------------------- 렌더·라우팅


def test_relation_box_renders_parent_and_reinterpret():
    conn = tracker.connect()
    a = _mk(conn, "부모 후보")
    b = _mk(conn, "현재 이슈")
    row = tracker.get(conn, b)
    cands = tracker.parent_candidates(conn, b)
    conn.close()
    html = issue_rel.render("tok", row, "/issues", chain=[row], pcands=cands)
    assert f'action="/issues/{b}/parent"' in html
    assert f'value="{a}"' in html and "(부모 없음)" in html
    assert f'action="/issues/{b}/reinterpret"' in html
    assert "재해석 등록" in html


def test_relation_box_hides_reinterpret_for_done():
    conn = tracker.connect()
    b = _mk(conn, "끝난 이슈")
    tracker.update(conn, b, state="done")
    row = tracker.get(conn, b)
    conn.close()
    html = issue_rel.render("tok", row, "/issues", chain=[row])
    assert "/reinterpret" not in html
    assert "/parent" in html     # 부모 지정은 완료 이슈에도 허용


def test_parse_issue_path_accepts_new_actions():
    assert console.parse_issue_path("/issues/12/parent") == (12, "parent")
    assert console.parse_issue_path("/issues/12/reinterpret") == (
        12, "reinterpret")
    assert console.parse_issue_path("/issues/12/parent/x") == (None, "")


def test_console_routes_new_actions_before_catchall():
    """action elif 가 없으면 else(handle_update)로 떨어져 폼에 없는 title/body/
    state 를 빈 값으로 덮어쓴다(followup trip-wire 와 같은 사고 유형) — 소스
    스캔으로 두 분기의 존재를 고정한다."""
    # 이슈 #737 — 소스 글자 대신 동작 표를 실제로 지나가 잰다.
    from helpers import issue_action_dispatch
    assert issue_action_dispatch("parent") == ["handle_parent"]
    assert issue_action_dispatch("reinterpret") == ["handle_reinterpret"]
