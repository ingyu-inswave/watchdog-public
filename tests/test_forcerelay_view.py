"""새 세션으로 넘어가기의 대화 면(이슈 #20300 작업 6, 시안 판단 10·11·33·34) — 흐름 조각이 넘기기 단계를 지금 줄로, 받아 둔 글을
흐름 끝 말풍선으로, 강제로 뜬 회차를 이음매 「강제 이어달리기」와 「인계문 n자 보기」로 그린다. 그리기는 아무것도 쓰지 않는다."""
import json
import re
from html import unescape

import forcerelay
import secretary_ledger
import sessionchat_data as sd
import talk_data as tk
import talkview
import tracker
import transcript_data as td


def _relay(conn, iid, state, **d):
    """relay 행 하나를 `state` 로 → id. 활성 단계는 `relay_set` 이 바로 쓴다(끝난 행만 상태를 못 바꾼다)."""
    rid = tracker.relay_begin(conn, iid, {"old_bg": d.get("old_bg", "")})
    tracker.relay_set(conn, rid, state, **d)
    return rid


def _issue(conn, tmp_path, monkeypatch, title="넘기기"):
    """회차 둘(2회차가 산 세션) → (iid, s2, b2)."""
    iid = tracker.create(conn, title, size="S")
    tk.session(conn, iid, 0, n=1)
    s2, b2 = tk.session(conn, iid, 60, n=2)
    tk.transcript(tmp_path, monkeypatch, s2, [td.turn_user("일", "p0", ts=tk.z(61)), td.answer("일 말", ts=tk.z(65))])
    return iid, s2, b2


def _frag_attr(h, name):
    m = re.match(rf'<div class="sc-frag"[^>]* {name}="([^"]*)"', h)
    return unescape(m[1]) if m else None


def test_stage_of_rules():
    conn = tracker.connect()
    iid = tracker.create(conn, "단계", size="S")
    assert forcerelay.stage_of(conn, iid) is None
    rid = _relay(conn, iid, "stopping", n_old=2, n_new=3, old_bg="aaaaaaaa")
    got = forcerelay.stage_of(conn, iid)
    assert (got["st"], got["id"], got["n_old"], got["n_new"], got["sec"]) == ("stopping", rid, 2, 3, False)
    tracker.relay_set(conn, rid, "failed", fail="launch", why="60초 안에 새 세션이 등록되지 않았다",
                      keep={"text": "글", "files": []})
    got = forcerelay.stage_of(conn, iid)
    assert (got["st"], got["fail"], got["why"], got["keep"]["text"], got["old_bg"]) == (
        "failed", "launch", "60초 안에 새 세션이 등록되지 않았다", "글", "aaaaaaaa")
    tracker.add_session(conn, iid, "", bg_id="bbbbbbbb")          # 그 뒤 세션이 섰다 — 실패 줄은 걷힌다
    assert forcerelay.stage_of(conn, iid) is None
    rid2 = _relay(conn, iid, "launching", n_old=3, n_new=4)
    tracker.relay_set(conn, rid2, "done", new_bg="cccccccc")
    assert forcerelay.stage_of(conn, iid) is None


def test_now_line_texts():
    for st, bold, rest in (("stopping", "2회차를 끄는 중", "— 15초 안에 안 멈추면 관제소가 프로세스를 끝낸다"),
                           ("killing", "2회차 프로세스를 끝내는 중", "— 멈춤 요청에 15초 동안 답이 없었다"),
                           ("launching", "3회차 뜨는 중", "— 그사이 보낸 글은 3회차가 받는다")):
        h = talkview.frelay_now_html({"st": st, "id": 1, "n_old": 2, "n_new": 3, "sec": False})
        assert 'data-kind="frelay"' in h and 'role="status"' in h and "role=\"alert\"" not in h
        assert bold in h and rest in h
        assert "progress_activity" in h and "spin" in h
    stop = talkview.frelay_now_html({"st": "failed", "fail": "stop", "why": "x", "n_old": 2, "n_new": 3,
                                     "old_bg": "aaaaaaaa"})
    assert 'class="now bad"' in stop and 'data-kind="frelay"' in stop and 'role="alert"' in stop
    assert "2회차를 끄지 못했다" in stop
    assert "— 멈춤 요청도 프로세스 끝내기도 듣지 않았다. 3회차는 안 띄웠고 쓴 글은 글 칸에 돌려놓았다" in stop
    assert '<a class="btn ghost" href="/sessions?s=aaaaaaaa">' in stop and "세션 목록으로" in stop and "arrow_right_alt" in stop
    assert "report_problem" in stop
    away = talkview.frelay_now_html({"st": "failed", "fail": "launch", "why": "x", "n_old": 2, "n_new": 3}, "w1", "w1 이 닿지 않는다")
    assert "relaunch" not in away and "받는다. w1 이 닿지 않는다" in away
    assert "w1 에 다시 띄우기" in talkview.frelay_now_html({"st": "failed", "fail": "launch", "why": "x", "n_old": 2, "n_new": 3}, "w1")
    launch = talkview.frelay_now_html({"st": "failed", "fail": "launch", "why": "60초 안에 새 세션이 등록되지 않았다",
                                       "n_old": 2, "n_new": 3, "old_bg": "aaaaaaaa"})
    assert 'class="now bad"' in launch and 'role="alert"' in launch and "3회차를 못 띄웠다" in launch
    assert "— 60초 안에 새 세션이 등록되지 않았다. 2회차는 껐다. 인계문과 쓴 글은 다음에 뜨는 세션이 받는다" in launch
    assert '<button class="btn ghost" type="button" data-act="relaunch">' in launch and "다시 띄우기" in launch
    assert "play_circle" in launch and "/sessions" not in launch
    begin = talkview.frelay_now_html({"st": "failed", "fail": "begin", "why": "첨부를 저장하지 못했다 — 디스크",
                                      "n_old": 2, "n_new": 3, "old_bg": "aaaaaaaa"})
    assert 'role="alert"' in begin and "새 세션으로 넘어가지 못했다" in begin
    assert "— 첨부를 저장하지 못했다 — 디스크. 2회차는 끄지 않았다. 쓴 글은 글 칸에 돌려놓았다" in begin
    assert "끄지 못했다" not in begin and "data-act" not in begin
    # 끄기 전 실패가 번호를 적기 전이면(`n_old` 모름) 번호 없는 글(리뷰 1회차 Minor 7)
    nobody = talkview.frelay_now_html({"st": "failed", "fail": "begin", "why": "첨부를 저장하지 못했다",
                                       "n_old": None, "n_new": None, "old_bg": ""})
    assert "— 첨부를 저장하지 못했다. 옛 세션은 끄지 않았다. 쓴 글은 글 칸에 돌려놓았다" in nobody
    assert "None" not in nobody and "회차는 끄지 않았다" not in nobody


def test_flow_draws_stage_and_parked(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, s2, b2 = _issue(conn, tmp_path, monkeypatch)
    cid = tracker.park_chat(conn, iid, "m1abc2def", "넘길 글", [], kind="first")
    rid = _relay(conn, iid, "stopping", n_old=2, n_new=3, old_bg=b2, first=cid)
    reg = [sd.reg(sid=s2, bg=b2, status="busy")]
    code, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=reg)
    assert code == 200
    assert _frag_attr(h, "data-block") == "frelay"
    fr = json.loads(_frag_attr(h, "data-fr"))
    assert (fr["st"], fr["id"], fr["n_old"], fr["n_new"]) == ("stopping", rid, 2, 3)
    assert 'class="now" data-kind="frelay"' in h and "2회차를 끄는 중" in h
    sig = json.loads(_frag_attr(h, "data-sig"))
    assert sig["kind"] == "frelay" and sig["tools"] == []
    k = h.index('data-k="m:m1abc2def"')
    assert "3회차가 뜨면 보냄" in h[k:] and "넘길 글" in h[k:]
    assert h.index("일 말") < k                                            # 흐름 끝에 선다
    # 단계가 없으면 뿌리 data-fr 은 빈 글이다
    tracker.relay_set(conn, rid, "done", new_bg="cccccccc")
    tracker.drop_parked_chat(conn, iid, cid)
    code, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=reg)
    assert _frag_attr(h, "data-fr") == "" and _frag_attr(h, "data-block") != "frelay"


def test_old_lost_bubble_hides_resend_while_parked_copy_waits(tmp_path, monkeypatch):
    """넘기는 중에 누른 다시 보내기 — 받아 둔 사본(`sid=''`)이 옛 행을 `resend_of` 로 가리키면 옛 말풍선은 「아래에 다시 보냈다」다."""
    conn = tracker.connect()
    iid, s2, b2 = _issue(conn, tmp_path, monkeypatch)
    old = tk.chat(conn, iid, 70, s2, "c0ld0000a", "잃은 글")
    tracker.set_session_chat_state(conn, old, "failed", reason="소켓 실패")
    reg = [sd.reg(sid=s2, bg=b2, status="busy")]
    _c, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=reg)
    assert 'data-sa="resend"' in h[h.index('data-k="m:c0ld0000a"'):]
    tracker.park_chat(conn, iid, "c0py0000b", "잃은 글", [], kind="gap", resend_of=old)
    _relay(conn, iid, "stopping", n_old=2, n_new=3, old_bg=b2)
    _c, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=reg)
    assert 'data-sa="resend"' not in h and "아래에 다시 보냈다" in h
    assert 'data-k="m:c0ld0000a"' in h and 'data-k="m:c0py0000b"' in h        # 옛 글은 흐름에 그대로 있다


def test_stamp_changes_with_stage(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, s2, b2 = _issue(conn, tmp_path, monkeypatch)
    reg = [sd.reg(sid=s2, bg=b2, status="busy")]

    def stamp():
        return talkview.flow_stamp(conn, iid, sid="", frm="", before="", session="", registry=reg, agents=None, memo={})
    a = stamp()
    rid = _relay(conn, iid, "stopping", n_old=2, n_new=3, old_bg=b2)
    b = stamp()
    tracker.relay_set(conn, rid, "killing")
    c = stamp()
    assert a != b and b != c
    assert forcerelay.stamp(conn, iid)[:2] == (rid, "killing") and forcerelay.stamp(conn, iid)[3] is True
    # 300초가 지나 표식이 낡으면 넷째 칸이 바뀐다 — 같은 행이어도 도장이 달라져 단계 그림이 걷힌다
    conn.execute("UPDATE session_ctl SET updated=? WHERE id=?", (tk.loc(-4000), rid))
    conn.commit()
    assert forcerelay.stamp(conn, iid)[3] is False and forcerelay.stage_of(conn, iid) is None


def test_launch_failure_block_and_relaunch(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, s2, b2 = _issue(conn, tmp_path, monkeypatch)
    cid = tracker.park_chat(conn, iid, "m2abc2def", "남은 글", [], kind="first")
    rid = _relay(conn, iid, "launching", n_old=2, n_new=3, old_bg=b2, first=cid)
    tracker.relay_set(conn, rid, "failed", fail="launch", why="60초 안에 새 세션이 등록되지 않았다")
    code, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=[])     # 옛 세션은 꺼졌다
    assert code == 200 and _frag_attr(h, "data-block") == "frelay_fail"
    assert _frag_attr(h, "data-relaunch") == "next"                       # 진짜 판정(`talkacts.relaunch_kind`) — 끊긴 회차
    assert 'class="now bad" data-kind="frelay"' in h and "3회차를 못 띄웠다" in h and 'data-act="relaunch"' in h
    k = h.index('data-k="m:m2abc2def"')
    assert "다음 회차가 뜨면 보냄" in h[k:]
    sig = json.loads(_frag_attr(h, "data-sig"))
    assert sig["kind"] == "frelay_fail"
    assert json.loads(_frag_attr(h, "data-fr"))["fail"] == "launch"


def test_launch_failure_clears_when_new_session_registers_late(tmp_path, monkeypatch):
    """「60초 안에 새 세션이 등록되지 않았다」 — 새 세션 행은 실패 앞에 적혔다. 그 세션이 늦게 등록부에 서면 실패 줄·「다시 띄우기」·
    `frelay_fail` 은 걷히고 평소 지금 줄이다(판단 34)."""
    conn = tracker.connect()
    iid, s2, b2 = _issue(conn, tmp_path, monkeypatch)
    rid = _relay(conn, iid, "launching", n_old=2, n_new=3, old_bg=b2)
    s3, b3 = tk.session(conn, iid, 120, n=3)                              # 띄우기 때 적힌 새 세션 행
    tk.transcript(tmp_path, monkeypatch, s3, [td.turn_user("인계문", "p3", ts=tk.z(121))])
    tracker.relay_set(conn, rid, "failed", fail="launch", why="60초 안에 새 세션이 등록되지 않았다", new_bg=b3)
    _c, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=[])
    assert _frag_attr(h, "data-block") == "frelay_fail"                     # 아직 안 섰다 — 실패 그대로
    reg = [sd.reg(sid=s3, bg=b3, status="busy")]
    code, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=reg)
    assert code == 200 and _frag_attr(h, "data-block") == "busy"
    assert "못 띄웠다" not in h and 'data-kind="frelay"' not in h and _frag_attr(h, "data-fr") == ""
    assert 'class="now" data-kind="busy"' in h
    _c, h2 = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=None)   # 등록부를 못 읽으면 실패를 둔다
    assert "3회차를 못 띄웠다" in h2


def test_stop_failure_keeps_live_block(tmp_path, monkeypatch):
    """끄기 실패는 옛 세션이 살아 있다 — 뿌리 `data-block` 은 평소 종류이고 실패 줄은 산 세션 지금 줄 아래에 선다."""
    conn = tracker.connect()
    iid, s2, b2 = _issue(conn, tmp_path, monkeypatch)
    rid = _relay(conn, iid, "killing", n_old=2, n_new=3, old_bg=b2)
    tracker.relay_set(conn, rid, "failed", fail="stop", why="안 멈췄다", keep={"text": "돌려줄 글", "files": []})
    reg = [sd.reg(sid=s2, bg=b2, status="idle")]
    code, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=reg)
    assert code == 200 and _frag_attr(h, "data-block") not in ("frelay", "frelay_fail")
    mid = h[h.index('class="sc-mid"'):]
    assert mid.index('class="now" data-kind="') < mid.index('class="now bad" data-kind="frelay"')
    assert "2회차를 끄지 못했다" in h and f"/sessions?s={b2}" in h
    assert json.loads(_frag_attr(h, "data-fr"))["keep"]["text"] == "돌려줄 글"


def _force_gen(conn, tmp_path, monkeypatch, *, sec=False, brief_len=1234):
    iid = tracker.create(conn, "강제", size="S")
    if sec:
        tracker.update(conn, iid, tags=secretary_ledger.TAG)
    s1, b1 = tk.session(conn, iid, 0, n=1)
    s2, b2 = tk.session(conn, iid, 60, n=2)
    tk.transcript(tmp_path, monkeypatch, s1, [td.turn_user("일", "p0", ts=tk.z(1))])
    tk.transcript(tmp_path, monkeypatch, s2, [td.turn_user("인계문", "p1", ts=tk.z(61)), td.answer("이어 일함", ts=tk.z(65))])
    tracker.lease_add(conn, iid, "force", b1, b2)
    rid = _relay(conn, iid, "launching", n_old=1, n_new=2, old_bg=b1, sec=sec)
    tracker.relay_set(conn, rid, "done", new_bg=b2, brief="x" * brief_len, brief_len=brief_len)
    return iid, b2


def test_force_seam(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, b2 = _force_gen(conn, tmp_path, monkeypatch)
    code, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=[])
    assert code == 200
    seam = h[h.index(f'id="s-{b2}"'):]
    seam = seam[:seam.index("</details>")]
    assert f"2회차 · 강제 이어달리기 · {tk.loc(60)[11:16]} 시작" in seam
    assert '<details class="ho tk-brief"' in seam and f'data-brief="/issues/{iid}/relay-now/brief?sid8={b2}"' in seam
    assert "인계문 1,234자 보기" in seam and '<div class="full"></div>' in seam
    assert "HANDOFF 보기" not in h


def test_force_seam_secretary_says_brief_only(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid, b2 = _force_gen(conn, tmp_path, monkeypatch, sec=True)
    _c, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=[])
    seam = h[h.index(f'id="s-{b2}"'):]
    seam = seam[:seam.index("</details>")]
    assert "인계문 보기" in seam and "1,234자" not in seam


def test_relay_lease_seam_unchanged(tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "인계", size="S")
    s1, b1 = tk.session(conn, iid, 0, n=1)
    s2, b2 = tk.session(conn, iid, 60, n=2, origin="inherit")
    tk.transcript(tmp_path, monkeypatch, s2, [td.turn_user("발사 글", "p1", ts=tk.z(61))])
    tracker.lease_add(conn, iid, "relay", b1, b2)
    _c, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=[])
    assert "2회차 · 1회차에서 인계" in h and "강제 이어달리기" not in h and "tk-brief" not in h


def test_handed_row_gloss(tmp_path, monkeypatch):
    """넘긴 뒤 — 새 세션 행으로 옮겨진 받아 둔 글(`via='relay'`)은 「받음」이다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "넘김", size="S")
    tk.session(conn, iid, 0, n=1)
    s2, b2 = tk.session(conn, iid, 60, n=2)
    tk.transcript(tmp_path, monkeypatch, s2, [td.turn_user("인계문", "p1", ts=tk.z(61))])
    cid = tracker.park_chat(conn, iid, "m3abc2def", "넘긴 글", [], kind="first")
    tracker.unpark_chat(conn, cid, sid=s2, state="sent")
    _c, h = talkview.render_flow(conn, iid, sid="", token="t", agents=None, registry=[sd.reg(sid=s2, bg=b2)])
    k = h.index('data-k="m:m3abc2def"')
    assert '<div class="sa-line">받음</div>' in h[k:k + 3000]
