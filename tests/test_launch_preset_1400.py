"""판에 발사 옵션(모델·effort) 미리 정하기(이슈 #1400).

재는 것:
1. 출처 순서 — 판에 정한 값 → 발사분(이 이슈·조상) → 설정 기본. 칸마다 따로 고른다.
2. 자동 발사 길이 실제로 그 값으로 띄운다 — 머지 재개·닫기 다음 판·인계 후속·합격선 안 이어달리기.
   발사 인자는 진짜 `_auto_launch` 를 태워 `dispatch.run_claude` 대역에서 잰다.
3. 판에 정한 값이 없으면 종전과 글자 그대로 같다(발사 줄·발사 인자).
4. 저장 게이트·표시(다음 판 사슬 줄·머지 띠·닫기 `next:` 줄)·CLI 인자.

사고(이슈 본문): #1399 를 「#1394 머지 뒤 opus·high」로 띄울 길이 없어 `wait:merge` 를 떼고 우회했더니 닫기의
다음 판 이어발사가 조상 값 opus·max 로 먼저 띄웠다.
"""
import importlib.machinery
import importlib.util
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import batch
import issues
import now_view
import tracker
from helpers import capture_notes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def launches(monkeypatch, tmp_path):
    """진짜 `_auto_launch` 가 부른 `run_claude` 의 (seq, model, effort) 를 모은다."""
    monkeypatch.setattr(batch, "PUSH_STATE_PATH", str(tmp_path / "push-state.json"))
    capture_notes(monkeypatch)
    out = []
    n = [0]

    def fake_run(prompt, seq, *a, **kw):
        n[0] += 1
        out.append({"seq": seq, "model": kw.get("model"), "effort": kw.get("effort"),
                    "skip_perms": kw.get("skip_perms")})
        return ("lbl", 0, f"backgrounded · 0a1b2c{n[0]:02d} · x")

    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run)
    return out


def _chain(conn):
    """뿌리 A(opus·max·skip_perms·auto_next 로 발사됨) + 자식 B(판에 high) + 자식 C(정하지 않음)."""
    a = tracker.create(conn, "[1/3] 뿌리", size="M")
    tracker.add_session(conn, a, "i1x1", bg_id="deadbeef", auto_next=1,
                        model="opus", effort="max", skip_perms=1)
    b = tracker.create(conn, "[2/3] 판 B", size="M", parent_id=a, tags="wait:merge")
    c = tracker.create(conn, "[3/3] 판 C", size="M", parent_id=a, tags="wait:merge")
    assert tracker.set_launch_preset(conn, b, effort="high") is True
    return a, b, c


# ── 1. 출처 순서 ─────────────────────────────────────────────────────────

def test_effective_opts_preset_wins_over_ancestor_launch(conn):
    a, b, c = _chain(conn)
    got_b = issues.effective_launch_opts(conn, b, batch._resume_opts(conn, b))
    got_c = issues.effective_launch_opts(conn, c, batch._resume_opts(conn, c))
    assert got_b == {"model": "opus", "effort": "high", "src": "판에 정한 값"}
    assert got_c == {"model": "opus", "effort": "max", "src": "발사분"}


def test_effective_opts_falls_back_to_settings(conn):
    iid = tracker.create(conn, "발사분 없음", size="M")
    got = issues.effective_launch_opts(conn, iid, {})
    assert got["src"] == "설정 기본"
    assert got["model"] == "opus" and got["effort"] == "-"     # 공장값
    tracker.set_launch_preset(conn, iid, model="sonnet")
    got = issues.effective_launch_opts(conn, iid, None)
    assert got == {"model": "sonnet", "effort": "-", "src": "판에 정한 값"}


def test_effective_opts_ignores_polluted_preset(conn):
    """DB 에 직접 들어온 목록 밖 값은 판에 정한 값으로 치지 않는다 — 원격 셸 인자가 되는 값이다."""
    iid = tracker.create(conn, "오염", size="M")
    conn.execute("UPDATE issue SET launch_model='gpt', launch_effort='turbo' WHERE id=?", (iid,))
    conn.commit()
    got = issues.effective_launch_opts(conn, iid, {"model": "sonnet", "effort": "low"})
    assert got == {"model": "sonnet", "effort": "low", "src": "발사분"}


# ── 2. 자동 발사 길 ──────────────────────────────────────────────────────

def test_merge_resume_launches_preset_board_with_its_effort(conn, launches):
    a, b, c = _chain(conn)
    n, summary = batch.resume_on_merge(a, "abc1234def", conn=conn)
    assert n == 2, summary
    by_seq = {x["seq"]: x for x in launches}
    assert by_seq[f"i{b}x1"]["effort"] == "high" and by_seq[f"i{b}x1"]["model"] == "opus"
    assert by_seq[f"i{c}x1"]["effort"] == "max"
    # 권한 우회는 판에 정하지 않는다 — 조상 발사분 승계 그대로
    assert by_seq[f"i{b}x1"]["skip_perms"] is True
    # 발사 기록도 그 값이다 — 다음 판이 이 행을 승계한다
    assert tracker.last_launch_session(conn, b)["effort"] == "high"
    # 판에 정한 값을 썼을 때만 발사 줄과 이슈 로그에 꼬리가 붙는다
    assert f"#{b} launched · 0a1b2c" in summary and "(판에 정한 값 opus·high)" in summary
    c_part = summary.split(f"#{c} ")[1].split(" · #")[0]
    assert "판에 정한 값" not in c_part
    assert any("판에 정한 값" in e["text"] for e in tracker.logs(conn, b))
    assert not any("판에 정한 값" in e["text"] for e in tracker.logs(conn, c))


def test_no_preset_launch_line_is_unchanged(conn, launches):
    """판에 정한 값이 없으면 발사 줄은 종전 글자 그대로다."""
    root = tracker.create(conn, "뿌리", size="M")
    tracker.add_session(conn, root, "i1x1", bg_id="deadbeef", auto_next=1,
                        model="sonnet", effort="low", skip_perms=1)
    kid = tracker.create(conn, "판", size="M", parent_id=root)
    line = issues._auto_launch(conn, kid, tracker.last_launch_session(conn, root), why="시험")
    assert line == "launched · 0a1b2c01 (시험)"
    assert (launches[0]["model"], launches[0]["effort"]) == ("sonnet", "low")


def _attach_report(c, iid):
    c.execute("INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
              (iid, "결과 리포트", 1, "2026-08-15T00:00:00"))
    c.commit()


def test_close_next_board_relaunch_uses_preset(conn, launches):
    a = tracker.create(conn, "[1/2] 판 A", size="M")
    tracker.add_session(conn, a, "i1x1", bg_id="abcd1234", auto_next=1,
                        model="opus", effort="max")
    b = tracker.create(conn, "[2/2] 판 B", size="M", parent_id=a)
    tracker.set_launch_preset(conn, b, model="opus", effort="high")
    _attach_report(conn, a)
    code, out = issues.handle_close_api(a, "판 A 끝", end="완료")
    assert code == 200 and "launched · 0a1b2c01" in out, out
    assert launches[0]["seq"] == f"i{b}x1" and launches[0]["effort"] == "high"
    next_line = [ln for ln in out.splitlines() if ln.startswith("next:")][0]
    assert next_line.endswith(" · 발사 옵션 opus·high(판에 정함)")


def test_close_next_line_without_preset_is_unchanged(conn, launches):
    a = tracker.create(conn, "[1/2] 판 A", size="M")
    b = tracker.create(conn, "[2/2] 판 B", size="M", parent_id=a)
    _attach_report(conn, a)
    _code, out = issues.handle_close_api(a, "끝", end="완료")
    next_line = [ln for ln in out.splitlines() if ln.startswith("next:")][0]
    assert next_line == f"next: #{b} [2/2] 판 B — {issues.OPS_SVC_BASE}/issues/{b}"


def test_handoff_followup_saves_preset_before_launch(conn, launches):
    a = tracker.create(conn, "원 이슈", size="M")
    tracker.add_session(conn, a, "i1x1", bg_id="deadbee1", auto_next=1,
                        model="opus", effort="max", skip_perms=1)
    code, text = issues.handle_handoff_api(a, "잔여", "", effort="high")
    assert code == 200 and "launched · 0a1b2c01" in text, text
    new_id = int(text.split("#")[1].split(" ")[0])
    assert tracker.get(conn, new_id)["launch_effort"] == "high"
    assert (launches[0]["model"], launches[0]["effort"]) == ("opus", "high")


def test_handoff_wait_merge_line_mentions_preset(conn, launches):
    a = tracker.create(conn, "원 이슈", size="M")
    tracker.add_session(conn, a, "i1x1", bg_id="deadbee1", auto_next=1,
                        model="opus", effort="max")
    code, text = issues.handle_handoff_api(a, "잔여", "", wait_merge="1",
                                           model="opus", effort="high")
    assert code == 200, text
    wait = [ln for ln in text.splitlines() if ln.startswith("wait:merge")][0]
    assert wait.endswith(" · 발사 옵션 opus·high(판에 정함)")
    assert launches == []


def test_handoff_rejects_unknown_preset_before_creating(conn, launches):
    a = tracker.create(conn, "원 이슈", size="M")
    before = conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]
    code, text = issues.handle_handoff_api(a, "잔여", "", effort="turbo")
    assert code == 400 and "effort" in text
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == before


def test_handoff_continue_saves_preset_on_same_issue(conn, launches):
    body = issues.apply_scope("본문", "- 이번 판은 X 까지. Y 는 밖")
    iid = tracker.create(conn, "합격선 있는 판", body=body, size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="deadbee1", auto_next=1,
                        model="opus", effort="max", skip_perms=1)
    code, text = issues.handle_handoff_api(iid, "잔여", "", effort="high")
    assert code == 200 and text.startswith(f"continue #{iid}"), text
    assert tracker.get(conn, iid)["launch_effort"] == "high"
    assert launches and launches[-1]["effort"] == "high"


def test_decision_resume_log_names_preset(conn, launches):
    iid = tracker.create(conn, "결정 판", tags=tracker.WAIT_DECISION_TAG, size="M")
    tracker.add_session(conn, iid, "i1x1", bg_id="aaaa1111", auto_next=0,
                        model="opus", effort="max", skip_perms=1)
    tracker.set_launch_preset(conn, iid, effort="high")
    did = tracker.add_decision(conn, iid, title="결정", body="본문", options=["가", "나"])
    tracker.answer_decision(conn, did, answer="1) 가", answer_opt=1, by="user")
    status, line = batch.resume_on_decision(conn, iid, by="user", source="answer")
    assert status == "launched", line
    assert line.endswith("(옵션 출처: 이 이슈 발사분 · 모델·effort 는 판에 정한 값)")
    assert launches[-1]["effort"] == "high"


def test_screen_manual_launch_keeps_form_choice(conn, monkeypatch):
    """사람이 발사 폼(「옵션 바꿔 띄우기」 접이)에서 고른 값이 이긴다 — 수동 발사는 `_auto_launch` 를 안 지난다."""
    iid = tracker.create(conn, "수동", size="M")
    tracker.set_launch_preset(conn, iid, model="opus", effort="high")
    got = {}

    def fake_run(prompt, seq, *a, **kw):
        got.update(model=kw.get("model"), effort=kw.get("effort"))
        return ("lbl", 0, "backgrounded · 0a1b2c99 · x")

    monkeypatch.setattr(issues.dispatch, "run_claude", fake_run)
    monkeypatch.setattr(issues, "_auto_launch",
                        lambda *a, **kw: pytest.fail("수동 발사가 자동 발사 길을 탔다"))
    form = {"token": [""], "model": ["sonnet"], "effort": ["low"]}
    issues.handle_session_launch(iid, form)
    assert got == {"model": "sonnet", "effort": "low"}


# ── 3. 저장 게이트 ───────────────────────────────────────────────────────

def test_update_gate_rejects_outside_values_and_blank_clears(conn):
    iid = tracker.create(conn, "게이트", size="M")
    assert tracker.update(conn, iid, launch_model="gpt") is False
    assert tracker.update(conn, iid, launch_effort="turbo") is False
    assert tracker.update(conn, iid, launch_model="-") is False   # 「지정 안 함」은 판에 적을 값이 아니다
    assert tracker.set_launch_preset(conn, iid, model="sonnet", effort="xhigh") is True
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("sonnet", "xhigh")
    assert tracker.set_launch_preset(conn, iid, effort="") is True     # '' 는 지움, None 은 안 건드림
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("sonnet", "")
    assert tracker.set_launch_preset(conn, iid) is False                # 바꿀 칸이 없다


def test_api_update_accepts_dash_as_clear_and_400s_bad(conn):
    iid = tracker.create(conn, "API", size="M")
    code, text = issues.handle_api_update(iid, {"launch_effort": ["high"]})
    assert code == 200 and json.loads(text)["launch_effort"] == "high"
    code, text = issues.handle_api_update(iid, {"launch_effort": ["-"]})
    assert code == 200 and json.loads(text)["launch_effort"] == ""
    code, text = issues.handle_api_update(iid, {"launch_model": ["gpt"]})
    assert code == 400 and "발사 옵션 model" in json.loads(text)["error"]


def _browser_form(**fields):
    """브라우저 폼 제출이 서버에 닿는 모양 — `console._do_post` 의 `parse_qs(raw)` 그대로(keep_blank_values 없음).
    빈 칸(「정하지 않음」)은 이 해석에서 키째 사라진다 — 그 길로 지우기가 되는지를 잰다."""
    import urllib.parse
    base = {"title": "편집", "state": "open", "size": "M"}
    return urllib.parse.parse_qs(urllib.parse.urlencode({**base, **fields}))


def test_detail_form_marker_and_blank_clears_through_real_parse(conn):
    iid = tracker.create(conn, "편집", size="M")
    tracker.set_launch_preset(conn, iid, model="opus", effort="high")
    form = _browser_form(launch_preset_form="1", launch_model="", launch_effort="")
    assert "launch_model" not in form and "launch_effort" not in form    # 전제 — 빈 칸은 키째 사라진다
    issues.handle_update(iid, form)
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("", "")


def test_detail_form_without_marker_keeps_preset(conn):
    """칸이 생기기 전의 폼(열어 둔 옛 탭)은 표식이 없다 — 정해 둔 값을 안 건드린다."""
    iid = tracker.create(conn, "편집", size="M")
    tracker.set_launch_preset(conn, iid, model="opus", effort="high")
    issues.handle_update(iid, _browser_form())
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("opus", "high")


def test_detail_form_marker_and_values_set(conn):
    iid = tracker.create(conn, "편집", size="M")
    issues.handle_update(iid, _browser_form(launch_preset_form="1", launch_model="sonnet",
                                            launch_effort="low"))
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("sonnet", "low")


def test_detail_form_clears_model_while_setting_effort(conn):
    iid = tracker.create(conn, "편집", size="M")
    tracker.set_launch_preset(conn, iid, model="opus", effort="max")
    issues.handle_update(iid, _browser_form(launch_preset_form="1", launch_model="",
                                            launch_effort="high"))
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("", "high")


def test_detail_page_shows_preset_line_and_selects(conn):
    iid = tracker.create(conn, "상세", size="M")
    tracker.set_launch_preset(conn, iid, model="opus", effort="high")
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    assert "다음 발사 opus·high (판에 정함)" in html
    assert 'name="launch_model"' in html and 'name="launch_effort"' in html
    assert "정하지 않음" in html
    assert 'name="launch_preset_form"' in html          # 지우기가 닿게 하는 표식


# ── 4. 표시 ──────────────────────────────────────────────────────────────

def test_next_pans_carries_preset_only_when_set(conn):
    import now_model
    a = tracker.create(conn, "뿌리", size="M")
    b = tracker.create(conn, "판 B", size="M", parent_id=a, tags="wait:merge")
    assert now_model.next_pans(conn, a) == [{"id": b, "title": "판 B", "auto": True}]
    tracker.set_launch_preset(conn, b, model="opus", effort="high")
    assert now_model.next_pans(conn, a) == [{"id": b, "title": "판 B", "auto": True,
                                             "launch": "opus·high"}]


def test_chain_and_next_line_tail():
    pans = [{"id": 9, "title": "판", "auto": True}]
    old_chain, old_line = now_view.chain_html(pans), now_view.next_line(pans)
    assert "opus·high" not in old_chain and "opus·high" not in old_line
    pre = [dict(pans[0], launch="opus·high")]
    assert "머지되면 자동 이어 실행 · opus·high" in now_view.chain_html(pre)
    assert "머지되면 자동 이어 실행 · opus·high" in now_view.next_line(pre)
    # 꼬리 말고는 글자 그대로다
    assert now_view.chain_html(pre).replace(" · opus·high", "") == old_chain
    assert now_view.next_line(pre).replace(" · opus·high", "") == old_line


# ── 5. CLI 인자 ──────────────────────────────────────────────────────────

def _load_bin(name):
    path = os.path.join(ROOT, "bin", name)
    mod_name = name.replace("-", "_") + "_cli_1400"
    spec = importlib.util.spec_from_loader(mod_name, importlib.machinery.SourceFileLoader(mod_name, path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_issue_new_splits_launch_opts():
    cli = _load_bin("issue-new")
    rest, model, effort, err = cli.split_launch(["제목", "--size", "M", "--model", "opus",
                                                 "--effort", "high"])
    assert (rest, model, effort, err) == (["제목", "--size", "M"], "opus", "high", "")
    # 값 자리의 「--effort」는 떼지 않는다
    rest, model, effort, err = cli.split_launch(["제목", "--body", "--effort", "--size", "M"])
    assert rest == ["제목", "--body", "--effort", "--size", "M"] and effort is None
    *_, err = cli.split_launch(["제목", "--effort", "turbo"])
    assert "effort" in err


def test_issue_followup_splits_launch_opts():
    cli = _load_bin("issue-followup")
    argv, model, effort = cli.split_launch(["issue-followup", "12", "잔여", "--model", "opus",
                                            "--effort", "high"])
    assert (argv, model, effort) == (["issue-followup", "12", "잔여"], "opus", "high")
    assert cli.parse_args(argv)[:2] == (12, "잔여")
    # 「-」는 지우기다 — 합격선 안 이어붙이기면 같은 이슈의 값을 지운다
    assert cli.split_launch(["x", "12", "잔여", "--effort", "-"])[2] == "-"
    # 값 자리의 「--model」은 떼지 않는다
    argv, model, _e = cli.split_launch(["x", "12", "잔여", "--body", "--model"])
    assert argv == ["x", "12", "잔여", "--body", "--model"] and model == ""
    with pytest.raises(SystemExit):
        cli.split_launch(["x", "12", "잔여", "--effort", "turbo"])


def test_issue_set_maps_launch_opts():
    cli = _load_bin("issue")
    assert cli.launch_fields("opus", "-") == {"launch_model": "opus", "launch_effort": "-"}
    assert cli.launch_fields(None, None) == {}


# ── 6. 조정 갈래·판 밖 발사(머지 전 리뷰) ─────────────────────────────────

def test_coord_fragment_launch_uses_ledger_over_preset(conn, _isolate_dispatch_run_claude):
    """조정자가 원장에 조각마다 적은 모델·effort 가 발사 시점의 명시 선택이라 이긴다(기록된 결정)."""
    from test_coord_launch import _plan
    _cid, (f1,) = _plan(conn, [("조각1", "—", "sonnet·low", "대기")])
    tracker.set_launch_preset(conn, f1, effort="high")
    code, obj = issues.handle_coord_launch_api(f1, "")
    assert code == 200 and obj["ok"], obj
    kw = _isolate_dispatch_run_claude[0][1]
    assert (kw["model"], kw["effort"]) == ("sonnet", "low")
    assert "판에 정한 값" not in obj["msg"]
    assert any("발사(sonnet·low)" in e["text"] for e in tracker.logs(conn, f1))


def test_spawn_notify_shows_the_values_actually_used(conn, monkeypatch, _isolate_dispatch_run_claude):
    import notify
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, kw.get("body"))) or True)
    iid = tracker.create(conn, "판 밖", size="S")
    tracker.set_launch_preset(conn, iid, model="opus", effort="high")
    line = issues._spawn_fire(conn, tracker.get(conn, iid), "판 밖 발사")
    assert line.startswith("launched"), line
    body = [b for k, b in sent if k == "spawn"][0]
    assert "opus·high·" in body
    kw = _isolate_dispatch_run_claude[0][1]
    assert (kw["model"], kw["effort"]) == ("opus", "high")


def test_coord_issue_hides_preset_everywhere(conn):
    """조정 이슈는 `_coord_launch` 가 판에 정한 값을 안 쓰므로 그 값을 말하지 않는다 — 머리 줄·사슬 꼬리·선택 칸."""
    import now_model
    root = tracker.create(conn, "뿌리", size="M")
    cid = tracker.create(conn, "큰 일", size="L", tags="조정", parent_id=root)
    conn.execute("UPDATE issue SET launch_model='opus', launch_effort='high' WHERE id=?", (cid,))
    conn.commit()
    assert tracker.launch_preset_label(tracker.get(conn, cid)) == ""
    assert "launch" not in now_model.next_pans(conn, root)[0]
    _code, html = issues.render_issue_detail("tok", cid)
    assert "판에 정함" not in html and 'name="launch_model"' not in html
    got = issues.effective_launch_opts(conn, cid, {"model": "sonnet", "effort": "low"})
    assert got["src"] == "발사분"
