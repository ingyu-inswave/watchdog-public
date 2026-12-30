"""이슈 #1799 — `issue-followup --outside` 로 딴 판 밖 자식을 부모 트랙에서 뗀다.

판 밖 자식은 일부러 부모 합격선 **밖**에 둔 일인데, 세 자리가 모든 자식을 부모의 남은 몫으로 읽었다 — ① 부모 다음 회차가
그것을 「다음 판」으로 집어 잔여를 그리로 보내라고 했고(`_next_open_pan` → `followup_block`), ② 부모를 닫을 때 미응답
결정이 그리로 이월됐고(`_open_child` → `_carry_decisions`), ③ 그것이 열려 있는 동안 사슬 완주(`done_chain`)가 늦었다.

축: ① 표식 — `--outside` 자식만 `판밖` 을 받고, `--wait-merge` 만 단 자식과 판밖 이슈의 보통 후속은 안 받는다(정확한
토큰 비교 — `판밖발사` 는 다른 표식이다) ② 트랙 — 부모는 판밖 자식과 그 아래를 다음 판으로 안 집고, 판밖 이슈는 부모
트랙을 안 집는다 ③ 닫기 — 결정이 판밖 자식으로 이월되지 않고, 판밖 자식만 열려 있으면 완주다 ④ 합격선 이슈의 결정
409 ② 가 `--outside` 대신 `issue-wait-decision` 을 안내한다 ⑤ 회귀 — `--wait-merge` 만 단 자식은 여전히 다음 판이다.
"""
import pytest

import issues
import notify
import tracker

OUT = "판밖"
SPAWN = "판밖발사"
_SCOPE = "이번 판은 A 를 닫는다\n- B 는 밖"


@pytest.fixture(autouse=True)
def _no_launch(monkeypatch):
    """등록 경로가 세션을 띄우지 않게 한다 — 발사는 이 판의 축이 아니다."""
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · z")


def _tags(conn, iid):
    return (tracker.get(conn, iid)["tags"] or "").split(",")


def _scoped(conn, title="부모 판", tags=""):
    return tracker.create(conn, title, body=issues.apply_scope("본문", _SCOPE), size="M", tags=tags)


def _followup(iid, title, **kw):
    code, text = issues.handle_handoff_api(iid, title, "잔여", **kw)
    assert code == 200, text
    first = text.splitlines()[0]
    assert first.startswith("followup #"), text
    return int(first.split("#")[1].split()[0])


def _pending_decision(conn, iid, text="[결정 필요] 값을 1 로 둘까 2 로 둘까"):
    lid = tracker.add_log(conn, iid, text)
    issues.decision_from_log(conn, iid, lid, text)
    conn.commit()


# ── ① 표식 ────────────────────────────────────────────────────────────

def test_outside_tag_is_its_own_name():
    assert tracker.OUTSIDE_TAG == OUT
    assert tracker.OUTSIDE_TAG != tracker.SPAWN_TAG


def test_outside_child_gets_the_marker(conn):
    p = _scoped(conn)
    kid = _followup(p, "판 밖 후속", outside="합격선 밖이다")
    assert OUT in _tags(conn, kid)
    assert OUT not in _tags(conn, p), "부모에 표식이 새면 부모가 제 트랙을 잃는다"


def test_outside_child_without_scope_also_gets_the_marker(conn):
    """합격선 구획이 없는 이슈에서도 `--outside` 는 세션의 판 밖 판단이다 — 같은 표식을 단다."""
    p = tracker.create(conn, "합격선 없는 판", size="M")
    kid = _followup(p, "판 밖 후속", outside="밖이다")
    assert OUT in _tags(conn, kid)


def test_outside_child_drops_the_repair_tag(conn):
    """자동 수리 이슈(이슈 #20277)의 판 밖 후속은 수리가 아닌 일이다 — 꼬리표를 물려받으면 이슈 목록에서 빠져 안 보인다."""
    p = _scoped(conn, tags="CI,auto:repair")
    assert _tags(conn, _followup(p, "판 밖 후속", outside="밖이다")) == ["CI", tracker.OUTSIDE_TAG]


def test_plain_child_keeps_the_repair_tag(conn):
    """이어받은 수리는 같은 일이라 수리 줄에 남는다."""
    p = tracker.create(conn, "수리", size="S", tags="CI,auto:repair")
    assert tracker.REPAIR_TAG in _tags(conn, _followup(p, "이어받은 수리"))


def test_wait_merge_only_child_has_no_marker(conn):
    # 합격선 이슈의 --wait-merge 는 자식 없이 같은 이슈에서 기다린다(이슈 #1779 D2-3) — 자식은 합격선 없는 판에서 생긴다.
    p = tracker.create(conn, "합격선 없는 판", size="M")
    kid = _followup(p, "머지 뒤 확인", wait_merge="1")
    assert OUT not in _tags(conn, kid)
    assert "wait:merge" in _tags(conn, kid)


def test_plain_followup_of_outside_issue_does_not_inherit(conn):
    """판밖 이슈의 보통 후속은 그 판밖 이슈의 다음 판이다 — 표식을 물려받으면 제 트랙에서 떨어져 나간다."""
    p = _scoped(conn)
    o = _followup(p, "판 밖 후속", outside="밖이다")
    f = _followup(o, "판밖 이슈의 다음 판")
    assert OUT not in _tags(conn, f)
    assert tracker.get(conn, f)["parent_id"] == o


def test_other_child_paths_strip_the_marker(conn):
    """자식 태그를 부모에서 짓는 다른 두 길 — 분할(`_spawn_child`, `_strip_wait`)과 상세 화면 후속 폼."""
    assert issues._strip_wait(f"a,{OUT},b") == "a,b"
    assert issues._strip_wait(f"a,{SPAWN},b") == "a,b"
    o = tracker.create(conn, "판밖 이슈", size="M", tags=f"관제소,{OUT}")
    kid = issues._spawn_child(conn, tracker.get(conn, o), "[2/2] 다음")
    assert _tags(conn, kid) == ["관제소"]
    code, _body, _loc = issues.handle_followup(o, {"title": ["잔여"], "token": ["t"]})
    assert code in (200, 302)
    form_kid = conn.execute("SELECT id FROM issue_task WHERE parent_id=? ORDER BY id DESC LIMIT 1",
                            (o,)).fetchone()["id"]
    assert form_kid != kid
    assert _tags(conn, form_kid) == ["관제소"]


# ── ② 트랙 ────────────────────────────────────────────────────────────

def _tree(conn):
    """P ─┬─ O(판밖) ── OC
          ├─ N(보통 자식, O 보다 뒤)
          └─ (O 의 보통 후속 F 는 N 보다 뒤)
    id 순서: P < O < OC < N < F — 옛 판정(사슬에서 더 큰 최소 id)이면 P 는 O 를, O 는 OC 다음 N 을 집는다."""
    p = _scoped(conn)
    o = _followup(p, "판 밖 후속", outside="밖이다")
    oc = tracker.create(conn, "판밖 이슈의 자식", size="S", parent_id=o)
    n = tracker.create(conn, "부모의 보통 자식", size="S", parent_id=p)
    f = _followup(o, "판밖 이슈의 다음 판")
    return p, o, oc, n, f


def test_parent_next_pan_skips_outside_child_and_its_descendants(conn):
    p, o, oc, n, f = _tree(conn)
    assert issues._next_open_pan(conn, p)["id"] == n


def test_parent_next_pan_is_none_when_only_outside_track_is_open(conn):
    p = _scoped(conn)
    o = _followup(p, "판 밖 후속", outside="밖이다")
    tracker.create(conn, "판밖 이슈의 자식", size="S", parent_id=o)
    assert issues._next_open_pan(conn, p) is None


def test_outside_issue_next_pan_stays_in_its_own_track(conn):
    p, o, oc, n, f = _tree(conn)
    assert issues._next_open_pan(conn, o)["id"] == oc
    tracker.update(conn, oc, state="done")
    assert issues._next_open_pan(conn, o)["id"] == f, "판밖 이슈가 부모 트랙(N)을 다음 판으로 집었다"


def test_track_open_members(conn):
    p, o, oc, n, f = _tree(conn)
    assert sorted(r["id"] for r in issues._track_open_members(conn, p)) == [n]
    assert sorted(r["id"] for r in issues._track_open_members(conn, n)) == [p]
    assert sorted(r["id"] for r in issues._track_open_members(conn, o)) == [oc, f]
    assert sorted(r["id"] for r in issues._track_open_members(conn, f)) == [o, oc]
    # 표시용 사슬은 그대로다(이 판 밖) — 판밖 자식도 사슬 구성원이다.
    assert sorted(r["id"] for r in tracker.open_chain_members(conn, p)) == [o, oc, n, f]


def test_spawn_tag_is_not_the_outside_tag(conn):
    """`판밖발사` 만 단 자식은 판밖 트랙이 아니다 — 부분 문자열로 재면 남의 표식을 잡는다."""
    p = _scoped(conn)
    s = tracker.create(conn, "판 밖 발사 자식", size="S", parent_id=p, tags=SPAWN)
    assert issues._next_open_pan(conn, p)["id"] == s
    assert issues._open_child(conn, p)["id"] == s


# ── ③ 닫기 ────────────────────────────────────────────────────────────

def test_open_child_skips_outside_child(conn):
    p = _scoped(conn)
    n = tracker.create(conn, "보통 자식", size="S", parent_id=p)
    o = _followup(p, "판 밖 후속", outside="밖이다")
    assert o > n
    assert issues._open_child(conn, p)["id"] == n
    tracker.update(conn, n, state="done")
    assert issues._open_child(conn, p) is None


def test_close_does_not_carry_decisions_into_outside_child(conn):
    p = _scoped(conn)
    _pending_decision(conn, p)
    o = _followup(p, "판 밖 후속", outside="밖이다")
    code, text = issues.handle_close_api(p, "요약", no_report="시험", end="완료")
    assert code == 409, text
    assert tracker.get(conn, p)["state"] != "done"
    assert not tracker.unanswered_decisions(conn, o), "결정이 판밖 자식으로 옮겨 갔다"


def test_close_with_only_outside_track_open_is_chain_done(conn, monkeypatch):
    emitted = []
    monkeypatch.setattr(notify, "emit", lambda kind, *a, **k: emitted.append(kind))
    p = _scoped(conn)
    tracker.add_session(conn, p, "i1x1", bg_id="abcd1234", notify=1)
    o = _followup(p, "판 밖 후속", outside="밖이다")
    tracker.create(conn, "판밖 이슈의 자식", size="S", parent_id=o)
    code, text = issues.handle_close_api(p, "요약", no_report="시험", end="완료")
    assert code == 200, text
    assert "next:" not in text, "판밖 트랙을 다음 판으로 안내했다"
    assert emitted.count("chain_done") == 1
    assert "next_round" not in emitted


def test_close_with_normal_child_open_is_not_chain_done(conn, monkeypatch):
    """대조 — 부모 트랙에 열린 보통 자식이 있으면 종전대로 다음 판 안내가 나가고 완주가 아니다."""
    emitted = []
    monkeypatch.setattr(notify, "emit", lambda kind, *a, **k: emitted.append(kind))
    p = _scoped(conn)
    tracker.add_session(conn, p, "i1x1", bg_id="abcd1234", notify=1)
    _followup(p, "판 밖 후속", outside="밖이다")
    n = tracker.create(conn, "보통 자식", size="S", parent_id=p)
    code, text = issues.handle_close_api(p, "요약", no_report="시험", end="완료")
    assert code == 200, text
    assert f"next: #{n} " in text
    assert "chain_done" not in emitted


def test_chain_has_notify_is_track_scoped(conn):
    """완주 알림 게이트도 완주를 잰 트랙과 같은 집합을 본다 — 판밖 트랙의 알림 opt-in 이 부모 트랙의 완주를 울리지 않고,
    그 반대도 같다."""
    p = _scoped(conn)
    o = _followup(p, "판 밖 후속", outside="밖이다")
    tracker.add_session(conn, o, "i2x1", bg_id="beef1234", notify=1)
    assert tracker.chain_has_notify(conn, o) is True
    assert tracker.chain_has_notify(conn, p) is False


# ── ④ 합격선 이슈의 결정 409 ────────────────────────────────────────────

def test_scoped_decision_409_points_to_wait_decision(conn):
    p = _scoped(conn)
    _pending_decision(conn, p)
    code, text = issues.handle_close_api(p, "요약", no_report="시험")
    assert code == 409
    assert f"/issue-wait-decision {p}" in text
    assert "--outside" not in text, "판밖 자식은 결정을 받지 않는다 — 따라도 같은 409 다"
    assert "issue-answer" in text and "--drop-decisions" in text


# ── ⑤ 회귀 — 머지 대기 후속은 여전히 다음 판이다 ────────────────────────

def test_wait_merge_child_is_still_next_pan_and_open_child(conn):
    p = tracker.create(conn, "합격선 없는 판", size="M")     # 합격선 이슈는 자식을 안 만든다(이슈 #1779 D2-3)
    kid = _followup(p, "머지 뒤 확인", wait_merge="1")
    assert issues._next_open_pan(conn, p)["id"] == kid
    assert issues._open_child(conn, p)["id"] == kid


# ── ⑥ 재해석 재등록은 판 밖이 아니다 — `--replace` 길(리뷰 회귀) ─────────────

def _load_cli(name):
    import importlib.machinery
    import importlib.util
    import os
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", name)
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_") + "_cli1799", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def _reinterpret_replacement(conn, tmp_path, iid, title="다시 쓴 제목"):
    """재해석 프롬프트의 `issue-followup` 줄을 세션이 치는 그대로 CLI 파서에 태워 등록한다 — 새 번호."""
    import shlex
    import prompt_pieces
    p = prompt_pieces.fill_machine(issues.reinterpret_prompt(tracker.get(conn, iid)))
    line = next(ln for ln in p.splitlines() if "bin/issue-followup" in ln)
    body = tmp_path / "new.md"
    body.write_text("## 배경\n원 이슈 재해석\n", encoding="utf-8")
    argv = [a.replace("<새 제목>", title).replace("/tmp/watchdog-redo.md", str(body)) for a in shlex.split(line.strip())]
    cli = _load_cli("issue-followup")
    argv, model, effort = cli.split_launch(argv)
    argv, replace = cli.split_replace(argv)
    (pid, ttl, text, launch, wait_push, wait_merge, outside, size, _o, _d) = cli.parse_args(argv)
    assert pid == iid and replace and not outside
    code, out = issues.handle_handoff_api(pid, ttl, text, launch=launch, wait_push=wait_push,
                                          wait_merge=wait_merge, outside=outside, size=size,
                                          model=model, effort=effort, replace=replace)
    assert code == 200, out
    first = out.splitlines()[0]
    assert first.startswith("followup #"), out
    return int(first.split("#")[1].split()[0])


def test_reinterpret_prompt_uses_replace_not_outside(conn):
    p = issues.reinterpret_prompt(tracker.get(conn, _scoped(conn)))
    line = next(ln for ln in p.splitlines() if "/issue-followup " in ln)
    assert "--replace" in line and "--outside" not in line


def test_reinterpret_replacement_is_the_original_track(conn, tmp_path):
    p = _scoped(conn)
    new = _reinterpret_replacement(conn, tmp_path, p)
    assert OUT not in _tags(conn, new)
    assert tracker.get(conn, new)["parent_id"] == p
    assert issues._next_open_pan(conn, p)["id"] == new
    assert issues._open_child(conn, p)["id"] == new


def test_closing_original_carries_decisions_into_replacement(conn, tmp_path):
    """종전 동작 그대로 — 재해석의 3단계 닫기가 미응답 결정을 대체 이슈로 옮기고 200 이다."""
    p = _scoped(conn)
    _pending_decision(conn, p)
    new = _reinterpret_replacement(conn, tmp_path, p)
    code, text = issues.handle_close_api(p, "재해석 재등록", no_report="재해석 재등록", end="인계")
    assert code == 200, text
    assert "decisions-carried: 1건" in text
    assert len(tracker.unanswered_decisions(conn, new)) == 1


def test_closing_original_points_next_at_replacement(conn, tmp_path, monkeypatch):
    emitted = []
    monkeypatch.setattr(notify, "emit", lambda kind, *a, **k: emitted.append(kind))
    p = _scoped(conn)
    tracker.add_session(conn, p, "i1x1", bg_id="abcd1234", notify=1)
    new = _reinterpret_replacement(conn, tmp_path, p)
    code, text = issues.handle_close_api(p, "재해석 재등록", no_report="재해석 재등록", end="인계")
    assert code == 200, text
    assert f"next: #{new} " in text and "next-manual:" in text      # 프롬프트가 --no-launch 로 등록한다
    assert "chain_done" not in emitted and "next_round" in emitted


def test_replace_without_scope_also_mints_a_plain_child(conn):
    p = tracker.create(conn, "합격선 없는 판", size="M")
    new = _followup(p, "대체", replace="재해석 재등록")
    assert OUT not in _tags(conn, new)


def test_replace_and_outside_together_are_refused(conn):
    p = _scoped(conn)
    before = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    code, text = issues.handle_handoff_api(p, "둘 다", "", outside="밖", replace="재해석")
    assert code == 400, text
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before


def _rows_and_logs(conn):
    return ([tuple(r) for r in conn.execute("SELECT * FROM issue_task ORDER BY id")],
            conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0])


def test_replace_on_ledger_with_unfinished_pans_is_refused(conn):
    """판이 남은 판 장부 이슈의 `--replace` 는 새 분할이다(이슈 #1779 D10 「어느 길로도」) — 새 번호를 따면 닫기 문지기가
    원 이슈 닫기를 거절해 트랙이 두 이슈로 갈라진다. 409 평문, 분할 거절과 같은 장부 안내, 아무것도 안 쓴다."""
    import config
    from test_pan_ledger import LEDGER          # 판 1 끝남 · 판 2 진행 · 판 3 상태 없음
    p = tracker.create(conn, "장부 트랙", size="L", body=LEDGER)
    before = _rows_and_logs(conn)
    code, text = issues.handle_handoff_api(p, "대체", "잔여", replace="재해석 재등록")
    assert code == 409, text
    assert issues.split_refusal(p, config.CLI_BIN) in text
    assert "판 2·3" in text and "다시 등록하려면 남은 판을 끝남·안 함으로 적은 뒤" in text
    assert f"{config.CLI_BIN}/issue-pan {p} <판> <상태>" in text
    assert _rows_and_logs(conn) == before


def test_replace_on_ledger_with_all_pans_closed_mints_as_before(conn):
    """판이 모두 끝남·안 함이면 갈라질 판이 없다 — 종전대로 새 번호(판 밖 표식 없음)."""
    from test_pan_ledger import LEDGER
    body = LEDGER.replace("상태: 진행", "상태: 끝남 abcdef1").replace(
        "### 판 3/3 – 매일 점검\n크기: M\n", "### 판 3/3 – 매일 점검\n크기: M\n상태: 안 함 12.1\n")
    assert issues.pan_ledger.unfinished(issues.pan_ledger.parse_ledger(body)) == []
    p = tracker.create(conn, "끝난 장부", size="L", body=body)
    new = _followup(p, "대체", replace="재해석 재등록")
    assert tracker.get(conn, new)["parent_id"] == p and OUT not in _tags(conn, new)


def test_cli_replace_flag(monkeypatch):
    cli = _load_cli("issue-followup")
    argv, replace = cli.split_replace(["x", "12", "제목", "--replace", "재해석", "--no-launch"])
    assert replace == "재해석" and argv == ["x", "12", "제목", "--no-launch"]
    # 값 자리의 `--replace` 는 옵션이 아니다(--body 의 값)
    argv, replace = cli.split_replace(["x", "12", "제목", "--body", "--replace"])
    assert replace == "" and argv == ["x", "12", "제목", "--body", "--replace"]
    with pytest.raises(SystemExit):
        cli.split_replace(["x", "12", "제목", "--replace"])
    with pytest.raises(SystemExit):
        cli.split_replace(["x", "12", "제목", "--replace", "  "])
    with pytest.raises(SystemExit) as e:
        cli.main(["x", "12", "제목", "--replace", "재해석", "--outside", "밖"])
    assert str(e.value) == cli.USAGE


def test_route_passes_replace_to_the_handler(tmp_path, monkeypatch):
    """`POST /issues/<id>/handoff?replace=…` 가 핸들러의 replace 로 간다 — 빠지면 재해석이 합격선 이슈에서 이어붙기로
    떨어져(`continue #`) 대체 이슈가 안 생긴 채 원 이슈만 닫힌다."""
    import urllib.error
    import urllib.parse
    import urllib.request
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    monkeypatch.setattr(console, "OPS_LOG", str(tmp_path / "ops.log"))
    c0 = tracker.connect()
    p = _scoped(c0)
    c0.close()
    q = urllib.parse.urlencode({"title": "대체", "replace": "재해석 재등록", "launch": "0"})
    with LiveConsole() as c:
        req = urllib.request.Request(c.base + f"/issues/{p}/handoff?{q}", data="본문".encode("utf-8"),
                                     method="POST", headers={"X-Watchdog-Token": "tok"})
        with urllib.request.urlopen(req, timeout=10) as r:
            code, text = r.status, r.read().decode("utf-8", "replace")
    assert code == 200 and text.splitlines()[0].startswith("followup #"), text
    new = int(text.splitlines()[0].split("#")[1].split()[0])
    c1 = tracker.connect()
    try:
        assert OUT not in _tags(c1, new)
    finally:
        c1.close()


# ── ⑦ 이슈 흐름의 「끝나면 →」 다음 판도 트랙이다 ──────────────────────────

def test_now_model_next_pans_skips_outside_child(conn):
    import now_model
    p = _scoped(conn)
    o = _followup(p, "판 밖 후속", outside="밖이다")
    n = tracker.create(conn, "부모의 보통 자식", size="S", parent_id=p)
    pans = now_model.next_pans(conn, p)
    assert [x["id"] for x in pans] == [n]
    assert pans[0].get("follow") == "close"


def test_now_model_next_pans_shows_outside_child_waiting_merge(conn):
    """머지를 기다리는 판 밖 후속은 머지 재개가 정말 띄우므로 「끝나면 →」에 auto 로 보인다 — 그 아래(판 밖 트랙)는
    부모 사슬이 아니라 거기서 멈춘다(재리뷰 Important)."""
    import batch
    import now_model
    p = _scoped(conn)
    o = _followup(p, "판 밖 후속", outside="밖이다", wait_merge="1")
    assert OUT in tracker.get(conn, o)["tags"].split(",")
    opened, _held = batch.merge_waiters(conn, p)
    assert o in [r["id"] for r in opened]
    g = tracker.create(conn, "판 밖 후속의 자식", size="S", parent_id=o)
    pans = now_model.next_pans(conn, p)
    assert [x["id"] for x in pans] == [o]
    assert pans[0]["auto"] is True
    assert g not in [x["id"] for x in pans]


def test_now_model_next_pans_outside_tag_only_cuts_children(conn):
    """판 밖 표식은 그 행과 부모 사이의 관계다 — 남의 판 밖 후속이 `issue_dep` 로 이 판에 걸리면 종전대로 보인다."""
    import now_model
    a = tracker.create(conn, "앞 판", size="S")
    other = _scoped(conn, title="다른 부모")
    o = _followup(other, "남의 판 밖 후속", outside="밖이다")
    tracker.add_dep(conn, o, a)
    conn.commit()
    assert [x["id"] for x in now_model.next_pans(conn, a)] == [o]
