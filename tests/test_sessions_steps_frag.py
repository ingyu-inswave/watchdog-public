"""펼친 조각과 사람 할 일 셋(이슈 #1024 spec 4.4, 수용 기준 2)."""
import datetime as dt
import os
import urllib.parse

import pytest
from transcript_data import lines, tool_result, tool_use

import claude_run
import decisions
import issues
import sessionlist as sl
import tracker

SID = "aaaaaaaa-1111-4222-8333-444444444444"
BG = SID[:8]
TT = "https://h"
NOW = dt.datetime(2026, 10, 12, 15, 0, 0)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _sess(conn, iid, bg, created, sid=""):
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin)"
                 " VALUES (?,?,?,?,?,'launch')", (iid, f"i{iid}", sid, created, bg))
    conn.commit()


def _transcript(rows, sid=SID):
    d = os.path.join(os.environ["WATCHDOG_CLAUDE_PROJECTS"], "-x")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, f"{sid}.jsonl"), "w", encoding="utf-8") as f:
        f.write(lines(rows))


def test_resume_href_is_the_same_address_as_issue_detail():
    assert issues.resume_href(TT, BG) == f"{TT}:8098/?arg={urllib.parse.quote(claude_run.attach_arg(BG))}"
    assert issues.resume_href("", BG) == "" and issues.resume_href(TT, "; rm") == ""


def test_answer_from_sessions_goes_back_and_is_the_same_record(conn):
    iid = tracker.create(conn, "답하기", size="M")
    did = tracker.add_decision(conn, iid, title="계획 승인", body="", options=["승인", "고침"])
    code, err, loc = decisions.handle_answer(did, {"opt": ["1"], "back": ["sessions"], "s": [BG], "step": ["3"]})
    assert code == 200, err
    assert loc == f"/sessions?s={BG}&step=3"
    row = tracker.get_decision(conn, did)
    assert row["state"] == "answered" and row["answered_by"] == "user"    # 결정 화면과 같은 기록


@pytest.mark.parametrize("form,want", [
    ({"back": ["sessions"], "s": ["https://evil"]}, "/sessions?view=rounds"),
    ({"back": ["sessions"], "s": [BG], "step": ["x1"]}, f"/sessions?s={BG}"),
    ({"back": ["elsewhere"]}, None),
])
def test_answer_back_has_no_open_redirect(conn, form, want):
    iid = tracker.create(conn, "리다이렉트", size="M")
    did = tracker.add_decision(conn, iid, title="q", body="", options=["a"])
    _c, _e, loc = decisions.handle_answer(did, {"opt": ["1"], **form})
    assert loc == (want or f"/decisions?d={did}")


def test_open_decision_step_has_answer_forms(conn):
    """근거가 없는 회차의 열린 결정도 「단계를 모르는」 묶음 안에서 답할 수 있다(사람 할 일이 사라지면 안 된다)."""
    iid = tracker.create(conn, "펼침", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    tracker.add_decision(conn, iid, title="계획 승인", body="", options=["승인"], at="2026-10-12T10:00:00")
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert 'action="/decisions/' in html and 'name="back" value="sessions"' in html
    assert f'name="s" value="{BG}"' in html and 'name="opt" value="1"' in html
    assert "여기서 답하면 결정 화면에서 답한 것과 같습니다" in html
    assert '<details class="sl-sdg" open>' in html             # 열린 것이 있으면 처음부터 연다


def test_open_card_step_has_resume_link_and_guidance(conn, monkeypatch):
    iid = tracker.create(conn, "카드", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    ask = {"questions": [{"header": "범위", "question": "어디까지?", "options": [{"label": "작게"}]}]}
    _transcript([tool_use("AskUserQuestion", "toolu_Z", ask, ts="2026-10-12T01:00:00.000Z")])
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert "답하기 ▸" in html and f"{TT}:8098/?arg=" in html and "어디까지?" in html
    assert "카드는 이 이슈의 대화 면에서 답합니다" in html          # 이슈 #2112 판 2 — 카드 답은 대화 면(#2245)


def test_past_card_shows_picked_answer_and_free_text(conn):
    iid = tracker.create(conn, "지난 카드", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    ask = {"questions": [{"header": "범위", "question": "어디까지?", "options": [{"label": "작게"}]},
                         {"header": "때", "question": "언제?", "options": [{"label": "오늘"}]}]}
    res = tool_result("toolu_Y", "ok", ts="2026-10-12T01:05:00.000Z")
    res["toolUseResult"] = {"answers": {"어디까지?": "작게", "언제?": "내일 아침"}}
    _transcript([tool_use("AskUserQuestion", "toolu_Y", ask, ts="2026-10-12T01:00:00.000Z"), res])
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert "작게" in html and "내일 아침" in html and "직접 씀" in html
    assert "답하기 ▸" not in html


def test_session_decided_free_and_summary(conn):
    iid = tracker.create(conn, "세션이 정함", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    did = tracker.add_decision(conn, iid, title="이름 고르기", body="", options=["a"], at="2026-10-12T10:00:00")
    tracker.answer_decision(conn, did, answer="a", answer_opt=1, by="session-decided")
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert "세션이 정한 것 1" in html and "이름 고르기" in html
    assert '<details class="sl-sum">' in html and "시작 09:00" in html


def test_relaunch_fragment_has_launch_form(conn):
    iid = tracker.create(conn, "멈춤", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert 'action="/sessions/launch"' in html and f'name="iid" value="{iid}"' in html and "다시 띄우기</button>" in html


def test_previous_rounds_link(conn):
    iid = tracker.create(conn, "두 회차", size="M")
    _sess(conn, iid, "bbbbbbbb", "2026-10-12T08:00:00")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert 'href="/sessions?s=bbbbbbbb"' in html


def test_fragment_rejects_bad_key(conn):
    html = sl.render_steps_fragment({"s": ["x' onload"]}, token="tok", ttyd_base=TT)
    assert "onload" not in html and "alert" in html


def test_launch_refuses_when_not_waiting(conn, monkeypatch):
    import sessguard
    iid = tracker.create(conn, "띄우기", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [{"sid": SID, "bg": BG, "pid": 1,
                                                              "status": "busy", "sock": ""}])
    code, msg, loc = sl.handle_launch({"iid": [str(iid)], "s": [BG]})
    assert code == 409 and loc == f"/issues/{iid}?look=notnext#launch"     # 이슈 #1487 — 머리 줄로 간다


def test_launch_uses_the_head_line_path(conn, monkeypatch):
    """판정 뒤는 이슈 상세 머리 줄의 한 번 누름과 같은 길이다(이슈 #1487 결정 20) — 옵션은 `manual_launch_opts`,
    `_auto_launch` 는 거치지 않는다."""
    import issues as im
    import sessguard
    iid = tracker.create(conn, "띄우기2", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    monkeypatch.setattr(im, "_auto_launch", lambda *a, **k: pytest.fail("자동 길을 거치지 않는다"))
    seen = {}

    def quick(c, i, row, opts, prompt, **kw):
        seen.update(i=i, opts=opts, kw=kw)
        return 200, f"/issues/{i}?launched=bbbbbbbb", im.LaunchResult("ok", bg="bbbbbbbb")
    monkeypatch.setattr(im, "_quick_launch", quick)
    code, msg, loc = sl.handle_launch({"iid": [str(iid)], "s": [BG]})
    assert (code, loc) == (200, f"/sessions?s={BG}") and seen["i"] == iid
    assert seen["opts"]["src_text"] == "이 이슈 발사분(1회차, 10-12 09:00)" and seen["opts"]["round"] == 2
    assert seen["kw"] == {}                                     # 경고 종류(`pf_seen`)·정지(`stop_first`)를 싣지 않는다


def test_launch_rejects_bad_iid():
    assert sl.handle_launch({"iid": ["1; x"], "s": [BG]})[0] == 400


def test_page_opens_row_and_step_from_query(conn):
    iid = tracker.create(conn, "주소 상태", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    tracker.add_decision(conn, iid, title="계획 승인", body="", options=["승인"], at="2026-10-12T10:00:00")
    html = sl.render_page("tok", {"s": [BG], "step": ["0"]}, now=NOW)
    assert f'class="sl-item open" data-key="{BG}"' in html and 'aria-expanded="true"' in html
    assert 'class="sl-st w open" data-i="0"' in html


def test_page_finds_round_outside_the_list(conn):
    iid = tracker.create(conn, "오래 끝남", size="M")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    _sess(conn, iid, "cccccccc", "2026-10-01T09:00:00")
    html = sl.render_page("tok", {"s": ["cccccccc"]}, now=NOW)
    assert "찾은 회차" in html and 'class="sl-item open" data-key="cccccccc"' in html


def test_console_routes_steps_and_launch(conn):
    """GET /sessions/steps 는 조각, POST /sessions/launch 는 토큰을 먼저 본다(실제 서버로 잰다)."""
    from helpers import LiveConsole
    iid = tracker.create(conn, "라우트", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    with LiveConsole() as lc:
        code, body = lc.get(f"/sessions/steps?s={BG}")
        assert code == 200 and "<html" not in body and "다시 띄우기</button>" in body
        code, _body = lc.post("/sessions/launch", {"iid": str(iid), "s": BG}, token="wrong")[:2]
        assert code == 403


def test_hold_issue_is_not_offered_relaunch(conn, monkeypatch):
    """보류(hold)는 사람이 일부러 세운 것 — 띄우기 단추도, 띄우기도 없다(spec 5.3 OPEN_STATES)."""
    import issues as im
    import sessguard
    iid = tracker.create(conn, "보류", size="M")
    conn.execute("UPDATE issue SET state='hold' WHERE id=?", (iid,)); conn.commit()
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert 'action="/sessions/launch"' not in html and "다시 띄우기</button>" not in html
    monkeypatch.setattr(im, "_quick_launch", lambda *a, **k: pytest.fail("보류 이슈를 띄웠다"))
    code, _msg, loc = sl.handle_launch({"iid": [str(iid)], "s": [BG]})
    assert code == 409 and loc == f"/issues/{iid}?look=notnext#launch"


# ── 이슈 #1117 리뷰 반영 — 3일 창 밖 흐름 전용 회차를 주소로 열기, 정상 종료·세움 회차의 띄우기 폼 ──
def _job(bg, state, updated):
    import json
    d = os.path.join(claude_run.JOBS_DIR, bg)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "state.json"), "w", encoding="utf-8") as f:
        json.dump({"state": state, "updatedAt": updated}, f)


def test_page_opens_flow_only_round_as_found_round(conn, monkeypatch):
    """6일 전 정상 종료한 열린 이슈 회차는 흐름 전용 행(`flow_only`)이라 목록에 안 선다 — `?s=` 로 열면(결정 답 뒤
    `decisions._back` 이 돌려보내는 주소) 「찾은 회차」로 그려야 한다. 목록에 있다고 보고 아무것도 안 그리면 안 된다."""
    import sessguard
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    iid = tracker.create(conn, "6일 전 회차 끝", size="M")
    _sess(conn, iid, "e0000006", "2026-10-06T09:00:00")
    _job("e0000006", "done", "2026-10-06T03:00:00.000Z")
    html = sl.render_page("tok", {"s": ["e0000006"]}, now=NOW)
    assert "찾은 회차" in html and 'class="sl-item open" data-key="e0000006"' in html


@pytest.mark.parametrize("state", ["done", "stopped"])
def test_done_or_stopped_round_fragment_keeps_launch_form(conn, monkeypatch, state):
    """정상 종료·세움 회차도 다음 회차 후보다(서버 게이트 `NEXT_ROUND`) — 「나를 기다림」에서 빠졌을 뿐 펼친 조각의
    「다시 띄우기」 폼은 그대로 둔다."""
    import sessguard
    monkeypatch.setattr(sessguard, "registry_rows", lambda: [])
    iid = tracker.create(conn, "끝난 회차", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    _job(BG, state, "2026-10-12T04:00:00.000Z")
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert 'action="/sessions/launch"' in html and f'name="iid" value="{iid}"' in html and "다시 띄우기</button>" in html


# ── 조용한 회차의 관전 링크 — `_fragment_for` → `render_steps(watch=)` 배선(이슈 #1119 리뷰 반영) ──

def _quiet(monkeypatch):
    """판정만 「일하는 중, 조용함」으로 — 관전 링크는 그 회차에만 선다. 나머지 재료는 진짜 `context_for` 그대로다."""
    real = sl.context_for

    def fake(conn, key, *, now=None):
        got = real(conn, key, now=now)
        return (got[0]._replace(v=sl.Verdict("work", "quiet")), got[1]) if got else got
    monkeypatch.setattr(sl, "context_for", fake)


def _issue_folders(tmp_path, monkeypatch, names, held=None):
    """edge 저장소의 이슈 폴더들 — 폴더 맵·허용목록을 돌린다. `held` 는 브랜치 맵({브랜치: 폴더 이름})."""
    import config
    import links
    import livediff
    root = tmp_path / "edge"
    root.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(root))
    paths = {n: str(root / ".worktrees" / n) for n in names}
    monkeypatch.setattr(links, "folder_map_for",
                        lambda repo: {n: [p] for n, p in paths.items()} if repo == "edge" else {})
    monkeypatch.setattr(links, "branch_map_for",
                        lambda repo: {b: [paths[n]] for b, n in (held or {}).items()} if repo == "edge" else {})
    monkeypatch.setattr(links, "worktree_index",
                        lambda: {n: livediff.WT(n, p, str(root), "develop") for n, p in paths.items()})


def test_quiet_round_watch_falls_back_to_the_single_issue_folder(conn, tmp_path, monkeypatch):
    """#1123 꼴 — 가장 늦은 요청의 브랜치는 머지돼 워크트리가 없지만 이슈 폴더 하나가 살아 있다. 묶음엔 관전이
    없으니 이슈 폴더로 한 번 더 묻는다. 링크는 그 폴더의 관전이다."""
    iid = tracker.create(conn, "요청 브랜치 워크트리 없음", size="M")
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-home", "초록")
    tracker.merge_req_mark(conn, rid, "merged", "0123abcd" * 5 + " 머지")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    _issue_folders(tmp_path, monkeypatch, [f"i{iid}-install-tty"], held={f"i{iid}-install-tty": f"i{iid}-install-tty"})
    _quiet(monkeypatch)
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert f'<p class="sl-lk"><a href="/live/i{iid}-install-tty">관전 ▸</a></p>' in html


def test_quiet_round_with_two_issue_folders_has_no_watch_link(conn, tmp_path, monkeypatch):
    """#893 꼴 — 폴더가 둘이면(브랜치 하나 + detached 하나) 어느 쪽도 집지 않는다."""
    iid = tracker.create(conn, "폴더 둘", size="M")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    _issue_folders(tmp_path, monkeypatch, [f"i{iid}-admin", f"i{iid}-before"], held={f"i{iid}-admin": f"i{iid}-admin"})
    _quiet(monkeypatch)
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert 'class="sl-lk"' not in html and "/live/" not in html


def test_quiet_round_watch_prefers_the_bundle(conn, tmp_path, monkeypatch):
    """양 상태 — 요청 브랜치를 워크트리 하나가 잡고 있으면 묶음의 관전이 먼저다(폴더 보충은 묶음이 비었을 때만)."""
    iid = tracker.create(conn, "요청 브랜치 워크트리 있음", size="M")
    tracker.merge_req_create(conn, iid, "feat-req", "초록")
    _sess(conn, iid, BG, "2026-10-12T09:00:00", sid=SID)
    _issue_folders(tmp_path, monkeypatch, ["wt-req", f"i{iid}-other"], held={"feat-req": "wt-req"})
    _quiet(monkeypatch)
    html = sl.render_steps_fragment({"s": [BG]}, token="tok", ttyd_base=TT)
    assert '<a href="/live/wt-req">관전 ▸</a>' in html and f"/live/i{iid}-other" not in html
