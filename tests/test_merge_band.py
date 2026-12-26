"""머지 진행 띠 그림(이슈 #1328 라운드 1) — 상세 머리·작업 흐름 패널·묶음 조각·받는 스크립트.

그물의 축: ① 상태마다 낱말(시안 r1b `src/band.js`·결정 7·9~13·31) ② 패널은 단추가 없다(결정 17) ③ 단계 자료 없음은
칸 셋(결정 33)·갱신 끊김 꼴은 숨겨 그려 둔다(결정 32) ④ 「끝나면 →」 다음 판 한 줄(「지금」 줄 그물은 그 줄과 함께 걷었다, #20192) ⑤ 묶음 조각이
자리마다 하나, 살아 있는 요청이면 4초·아니면 30초(결정 14, 구현자 검토 12~14·23) ⑥ 세 화면에 자리와 스크립트가 선다.
고정 시각은 `test_merge_progress` 의 `T0`(2026-10-27 19:00:00)·재료 함수를 그대로 쓴다.
"""
import datetime as dt
import re

import pytest
from helpers import LiveConsole, new_issue
from test_merge_progress import T0, _done_run, _history, _req, _running, iso

import flow_view as fv
import issues
import linestate
import merge_band as mb
import merge_gate_view
import merge_progress as mp
import merge_queue
import merge_worker
import now_view
import pcs
import sessionlist as sl
import tracker
import ui
from test_linepump import LG, NOW, TOWER
from test_linestate import lead, w  # noqa: F401 — `w` 는 픽스처


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _one(conn, iid, now, place="head", token="TOK"):
    bands = mb.issue_bands(conn, iid, now)
    assert len(bands) == 1, bands
    return mb.band_html(bands[0], place=place, token=token)


_GAP = re.compile(r'</?(?:p|div|section|form|button|code)\b[^>]*>|<(?:span|a) class="(?:mp-st|mp-sub|mp-repo|mp-btn|mpl-t)[^>]*>')


def _text(h):
    """태그를 걷은 글 — 낱말 판정용(아이콘 글자는 남는다). 블록과 머리 줄의 flex 칸 사이는 화면에서 틈이라 빈칸 하나로."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _GAP.sub(" ", h))).strip()


# ── 글 조각 ────────────────────────────────────────────────────────────────────

def test_dur_matches_the_mockup_words():
    assert [mb.dur(x) for x in (0, 9.6, 60, 90, 152, 3600, 3725)] == [
        "0초", "10초", "1분", "1분 30초", "2분 32초", "1시간 0분", "1시간 2분"]


def test_next_line_words_before_and_after_merge():
    pans = [{"id": 1332, "title": "관제소 UX 감사 4회차 고치기 — P1 5 + P2 S 20", "auto": False},
            {"id": 1333, "title": "x", "auto": False}]
    h = now_view.next_line(pans)
    assert _text(h) == "끝나면 #1332 관제소 UX 감사 4회차 고치기 — P1 5 + P… · 사람이 띄워야 함 · 외 1판"
    assert 'href="/issues/1332"' in h and "→" not in h
    assert "머지되면 자동 이어 실행" in now_view.next_line([dict(pans[0], auto=True)])
    assert _text(now_view.next_line([])) == "끝나면 이어지는 판 없음"
    assert _text(now_view.next_line([], merged=True)) == "다음 판 없음"
    assert _text(now_view.next_line(pans[:1], merged=True, auto_hm="18:46")).endswith("· 자동으로 떴다 18:46")
    assert _text(now_view.next_line(pans[:1], merged=True)).endswith("· 사람이 띄워야 함")


# ── 상태마다 띠 ────────────────────────────────────────────────────────────────

def test_running_band_words_and_live_markup(conn):
    _history(conn, 5)                                   # claude 보통 152초, 단계 보통 있음
    iid = tracker.create(conn, "도는 이슈", size="M")
    nxt = tracker.create(conn, "다음 판", size="M", parent_id=iid)
    rid, _ = _running(conn, iid, T0, done=[("pytest", 85)], cur="plugin-edgesquare")
    h = _one(conn, iid, T0 + dt.timedelta(seconds=100))
    t = _text(h)
    assert h.startswith(f'<section class="mp" data-state="run" data-rid="{rid}" data-mplive')
    assert "progress_activity 게이트 도는 중" in t and "전체 1분 40초째" in t
    start = mp._epoch(T0)
    assert f'data-mpel="{start:.0f}">1분 40초째' in h, "전체 경과는 집어 든 때부터 화면이 센다"
    assert "plugin-edgesquare 3/7 단계 · 이 단계 10초째 · 보통 7초" in t
    assert "19:03쯤 끝 · 게이트 보통 2분 32초 · 19:00 시작" in t and "(로그 추정)" not in t
    assert f"끝나면 #{nxt} 다음 판 · 닫히면 자동 이어 실행" in t      # 자식 판은 닫기가 띄운다(이슈 #1481)
    # 칸 일곱 — 끝남 둘, 도는 하나, 아직 넷. 보통 시간 비율
    segs = re.findall(r'class="mp-seg (\w+)" style="flex-grow:([\d.]+)"', h)
    assert [s for s, _ in segs] == ["done", "done", "run", "todo", "todo", "todo", "todo"]
    assert segs[1][1] == "90" and segs[2][1] == "7"
    assert 'aria-label="단계 7개 중 3번째 도는 중"' in h
    # 게이트 로그는 새 로그 보기 주소(라운드 2)로, 상세 머리라 단추가 있다
    assert f'href="/merge/{rid}/gate"' in h and "history 게이트 로그" in t and f"/merge/{rid}/log" not in h
    # 갱신 끊김 꼴은 숨겨 그려 둔다(결정 32)
    assert re.search(r'class="mp-st stale mp-off">.*sync.*갱신 끊김', h)
    assert '<span class="mp-seen"></span>에 본 값' in h
    assert "4초마다 다시 받는 중 — 위 값은 멈춘 값이다" in t


def test_a_running_band_whose_home_is_unreachable_says_unknown(conn, monkeypatch):
    """집이 안 닿으면 돌던 머지가 아직 도는지 모른다 — 「도는 중」도 지난 시간도 단계도 말하지 않는다(이슈 #20676)."""
    import pcmark
    _history(conn, 5)
    iid = tracker.create(conn, "도는 이슈", size="M")
    _running(conn, iid, T0, done=[("pytest", 85)], cur="plugin-edgesquare")
    monkeypatch.setattr(pcmark, "lost_home", lambda repo: "w1 이 25초째 닿지 않는다 · 마지막 값")
    h = _one(conn, iid, T0 + dt.timedelta(seconds=100))
    assert "모름" in _text(h) and "w1 이 25초째 닿지 않는다" in h and "data-mplive" in h
    assert "도는 중" not in h and "data-mpel" not in h and "progress_activity" not in h


def test_running_late_shows_deadline_sentence(conn):
    _history(conn, 5)
    iid = tracker.create(conn, "늦는 이슈", size="M")
    _running(conn, iid, T0, done=[("pytest", 85)], cur="plugin-edgesquare")
    t = _text(_one(conn, iid, T0 + dt.timedelta(seconds=200)))
    assert "보통보다 48초 늦음 · 19:20에 20분 시한 — 넘기면 실패로 끊긴다" in t
    assert "쯤 끝" not in t


def test_seed_normal_says_log_estimate_and_equal_width(conn):
    iid = tracker.create(conn, "씨앗", size="M")
    _running(conn, iid, T0, done=[("pytest", 30)], cur="hooks")
    h = _one(conn, iid, T0 + dt.timedelta(seconds=40))
    assert "게이트 보통 5분 46초(로그 추정)" in _text(h)
    assert set(re.findall(r'style="flex-grow:([\d.]+)"', h)) == {"1"}, "보통 기록 5번 전 — 같은 폭"
    assert "· 보통 기록 없음" in _text(h)


def test_no_stage_data_falls_back_to_three_boxes(conn):
    iid = tracker.create(conn, "옛 요청", size="M")
    _req(conn, iid, state="running", created=T0, updated=T0 + dt.timedelta(seconds=30))
    h = _one(conn, iid, T0 + dt.timedelta(seconds=90))
    t = _text(h)
    assert ("단계 자료 없음 — 원격 게이트가 줄을 끝에 한꺼번에 보내거나 배포 전에 등록된 요청") in t
    assert re.findall(r'class="mp-seg (\w+)"', h) == ["done", "run", "todo"]
    assert 'aria-label="단계 자료 없음"' in h and "전체 1분째" in t and "19:06쯤 끝" in t    # 19:00:30 + claude 씨앗 346.2초


def test_waiting_bands(conn):
    _history(conn, 5)
    run_iid = tracker.create(conn, "앞 건", size="M")
    _running(conn, run_iid, T0, done=[("pytest", 60)], cur="plugin-edgesquare")
    ap_iid = tracker.create(conn, "자동 차례", size="M")
    ap = _req(conn, ap_iid, state="approved", created=T0, updated=T0)
    h = _one(conn, ap_iid, T0 + dt.timedelta(seconds=100))
    t = _text(h)
    assert 'data-state="queue"' in h and "data-mplive" in h
    assert f"schedule 자동 차례 앞에 1건 · #{run_iid} plugin-edgesquare 단계" in t
    assert "19:03쯤 시작 · 19:05쯤 끝 · 게이트 보통 2분 32초" in t
    assert f'href="/merge/{ap}/gate"' in h, "자동 차례는 게이트 로그 입구가 있다"
    late = _text(_one(conn, ap_iid, T0 + dt.timedelta(seconds=400)))
    assert "앞 건이 보통보다 늦어 시작 시각 모름 · 게이트 보통 2분 32초" in late
    w_iid = tracker.create(conn, "승인 대기", size="M")
    _req(conn, w_iid, state="waiting", created=T0, updated=T0)
    hw = _one(conn, w_iid, T0 + dt.timedelta(seconds=100))
    tw = _text(hw)
    assert 'data-state="wait"' in hw and "priority_high 승인 대기 앞에 2건" in tw
    assert "자동 처리가 꺼져 있어 승인해야 차례에 든다" in tw and 'href="/merge">머지 큐에서 승인' in hw


def test_merged_band_and_auto_launch_time(conn):
    iid = tracker.create(conn, "머지된 이슈", size="M")
    nxt = tracker.create(conn, "이어지는 판", size="M", parent_id=iid)
    rid = _req(conn, iid, created=T0 - dt.timedelta(minutes=14), updated=T0 + dt.timedelta(seconds=160))
    _done_run(conn, rid, T0, 160)
    now = T0 + dt.timedelta(minutes=5)
    h = _one(conn, iid, now)
    t = _text(h)
    assert 'data-state="ok"' in h and "data-mplive" not in h
    assert "check_circle 머지됨 19:02" in t and "게이트 2분 32초 · 등록부터 16분 40초" in t
    assert f"다음 판 #{nxt} 이어지는 판 · 닫히면 자동 이어 실행" in t and "mp-btn" not in h
    conn.execute("INSERT INTO issue_log(issue_id, at, text) VALUES (?,?,?)",
                 (iid, iso(T0 + dt.timedelta(seconds=162)), f"[머지 재개] 대기 후속 1건 발사 — #{nxt}"))
    conn.commit()
    assert f"다음 판 #{nxt} 이어지는 판 · 자동으로 떴다 19:02" in _text(_one(conn, iid, now))


def test_merged_skipped_gate_wording(conn):
    iid = tracker.create(conn, "건너뜀", size="M")
    rid = _req(conn, iid, created=T0, updated=T0 + dt.timedelta(seconds=2))
    _done_run(conn, rid, T0, 2, gate_skipped=1)
    t = _text(_one(conn, iid, T0 + dt.timedelta(minutes=1)))
    assert "머지됨 19:00 게이트 건너뜀 — 브랜치에 main 끝이 이미 들어 있음" in t
    assert "다음 판 없음" in t


def _failed(conn, iid):
    rid = _req(conn, iid, state="failed", created=T0 - dt.timedelta(minutes=2), updated=T0 + dt.timedelta(seconds=61),
               detail="게이트 종료코드 1\nFAILED tests/x.py::t")
    tracker.merge_progress_reset(conn, rid, iso(T0))
    tracker.merge_progress_set(conn, rid, gate_start_at=iso(T0 + dt.timedelta(seconds=1)),
                               gate_end_at=iso(T0 + dt.timedelta(seconds=60)), gate_ok=0,
                               finished_at=iso(T0 + dt.timedelta(seconds=61)), gate_profile="claude",
                               gate_where="local")
    tracker.merge_stage_put(conn, rid, "준비", seq=0, started_at=iso(T0), ended_at=iso(T0), result="done")
    tracker.merge_stage_put(conn, rid, "짧은점검", seq=1, started_at=iso(T0), ended_at=iso(T0), result="done")
    tracker.merge_stage_put(conn, rid, "pytest", seq=2, started_at=iso(T0), ended_at=iso(T0 + dt.timedelta(seconds=59)),
                            result="fail")
    return rid


def test_failed_band_detail_has_log_then_quiet_retry(conn):
    iid = tracker.create(conn, "실패", size="M")
    rid = _failed(conn, iid)
    h = _one(conn, iid, T0 + dt.timedelta(days=2), token="TOK")
    t = _text(h)
    assert 'data-state="fail"' in h and "data-mplive" not in h
    assert "warning 머지 실패 19:01 pytest 단계 · 등록부터 3분 1초" in t
    assert "<code>게이트 종료코드 1</code>" in h
    assert re.findall(r'class="mp-seg (\w+)"', h)[:4] == ["done", "done", "fail", "close"], "못 간 단계는 「안 함」"
    acts = h[h.index('class="mp-acts mp-acts-end"'):]
    assert acts.index(f'href="/merge/{rid}/gate"') < acts.index(f'action="/merge/{rid}/retry"'), "로그 먼저"
    assert '<a class="mp-btn" href' in acts and 'class="mp-btn quiet">' in acts, "로그는 테두리, 재시도는 글자 단추"
    assert 'name="token" value="TOK"' in acts and "return confirm(" in acts


def test_failure_without_stage_says_unknown(conn):
    iid = tracker.create(conn, "옛 실패", size="M")
    _req(conn, iid, state="failed", detail="게이트 종료코드 1")
    assert "머지 실패" in _text(_one(conn, iid, T0)) and "단계 모름" in _text(_one(conn, iid, T0))


def test_panel_band_has_no_buttons_in_any_state(conn):
    _history(conn, 5)
    ids = []
    for k in range(4):
        ids.append(tracker.create(conn, f"이슈 {k}", size="M"))
    _running(conn, ids[0], T0, done=[("pytest", 60)], cur="hooks")
    _req(conn, ids[1], state="waiting", created=T0, updated=T0)
    _failed(conn, ids[2])
    r = _req(conn, ids[3], created=T0, updated=T0 + dt.timedelta(seconds=160))
    _done_run(conn, r, T0, 160)
    for iid in ids:
        h = _one(conn, iid, T0 + dt.timedelta(seconds=100), place="panel")
        assert "mp-btn" not in h and "<form" not in h and "mp-acts" not in h, iid
        assert 'class="mp"' in h


def test_two_repos_stack_with_repo_chip(conn):
    iid = tracker.create(conn, "두 저장소", size="M")
    _req(conn, iid, repo="edge", created=T0, updated=T0)
    _req(conn, iid, repo="claude", created=T0, updated=T0)
    h = mb.issue_slot(conn, iid, now=T0 + dt.timedelta(minutes=1))
    assert h.count('<section class="mp"') == 2
    assert re.findall(r'<span class="mp-repo">(\w+)</span>', h) == ["claude", "edge"]


# ── 자리와 묶음 조각 ────────────────────────────────────────────────────────────

def test_slot_poll_attributes_live_vs_idle(conn):
    iid = tracker.create(conn, "요청 없음", size="M")
    empty = mb.issue_slot(conn, iid, now=T0)
    assert empty == (f'<div class="mp-slot" data-mpk="head:{iid}" data-mppoll="30" '
                     f'data-mpnow="{mp._epoch(T0):.0f}" data-mpsrc="/merge/bands"></div>'), "띠 없는 자리도 선다(30초)"
    _req(conn, iid, state="approved", created=T0, updated=T0)
    assert 'data-mppoll="4"' in mb.issue_slot(conn, iid, now=T0)
    done = tracker.create(conn, "머지된", size="M")
    r = _req(conn, done, created=T0, updated=T0 + dt.timedelta(seconds=10))
    _done_run(conn, r, T0, 10)
    assert 'data-mppoll="30"' in mb.issue_slot(conn, done, now=T0 + dt.timedelta(minutes=1)), "끝난 띠뿐이면 30초"
    assert "data-frag" not in mb.issue_slot(conn, done, now=T0)


def test_slot_failure_is_a_gray_band_that_keeps_polling(conn, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(mp, "issue_bands", boom)
    h = mb.issue_slot(conn, 5, now=T0)
    assert 'data-mppoll="4"' in h and 'data-state="err"' in h
    assert "sync 머지 진행을 못 읽었다" in _text(h) and "RuntimeError: database is locked" in h
    assert "fail" not in re.findall(r'data-state="(\w+)"', h)


def test_parse_keys():
    assert mb.parse_keys(["head:12", "panel:7", "now", "now", "head:12", "bogus:1", "head:x", "head:", "panel:-1",
                          "head:1234567890"]) == [("head", 12), ("panel", 7)]     # 옛 「지금」 자리 `now` 는 버린다(#20192)
    assert len(mb.parse_keys([f"head:{i}" for i in range(20)])) == mb.KEYS_MAX


def test_fragment_batches_every_key(conn):
    _history(conn, 5)
    a = tracker.create(conn, "도는", size="M")
    _running(conn, a, T0, done=[("pytest", 60)], cur="hooks")
    b = tracker.create(conn, "없음", size="M")
    h = mb.render_fragment([f"head:{a}", f"panel:{b}", "now", "nonsense"], "TOK", now=T0 + dt.timedelta(seconds=90))
    assert h.startswith('<div class="mp-batch">') and h.endswith("</div>")
    keys = re.findall(r'class="mp-slot[^"]*" data-mpk="([^"]+)" data-mppoll="(\d+)"', h)
    assert keys == [(f"head:{a}", "4"), (f"panel:{b}", "30")]
    assert mb.render_fragment([], "TOK") == '<div class="mp-batch"></div>'


# ── 세 화면과 라우트 ────────────────────────────────────────────────────────────

def test_issue_detail_head_has_slot_under_branch_line_and_script(monkeypatch):
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "상세 띠")
        _req(conn, iid, state="approved", created=T0, updated=T0)
    finally:
        conn.close()
    code, h = issues.render_issue_detail("TOK", iid)
    assert code == 200
    head = h[h.index('<div class="card id-head">'):]
    slot = head.index(f'data-mpk="head:{iid}"')
    assert slot < head.index('<div class="id-grid">'), "머리 카드 안"
    assert ui.MERGE_BAND_JS in h and "자동 차례" in head[slot:head.index('<div class="id-grid">')]


def test_flow_panel_band_sits_under_big_cells_without_buttons(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "패널 띠")
        rid = _req(conn, iid, state="failed", created=T0, updated=T0, detail="게이트 종료코드 1")
    finally:
        conn.close()
    code, h = fv.render_panel("TOK", iid, now=T0)
    assert code == 200
    i_big, i_slot, i_foot = h.index('class="wf-big"'), h.index(f'data-mpk="panel:{iid}"'), h.index("data-wf-foot")
    assert i_big < i_slot < i_foot
    band = h[i_slot:i_foot]
    assert "머지 실패" in band and "mp-btn" not in band and f"/merge/{rid}/retry" not in band


def test_flow_page_carries_the_script(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_repos", lambda: [])
    monkeypatch.setattr(fv, "_build", lambda now: ([], [], "", {}, {}))
    assert ui.MERGE_BAND_JS in fv.render_page("TOK")


def test_route_through_the_socket(monkeypatch):
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "라우트")
        _req(conn, iid, state="approved", created=T0, updated=T0)
    finally:
        conn.close()
    with LiveConsole() as c:
        s, body = c.get(f"/merge/bands?k=head:{iid}&k=now&k=x")
        assert s == 200 and body.startswith('<div class="mp-batch">')
        assert re.findall(r'data-mpk="([^"]+)"', body) == [f"head:{iid}"]
        assert "자동 차례" in body


# ── 받는 스크립트 ──────────────────────────────────────────────────────────────

def test_script_contract():
    js = ui.MERGE_BAND_JS
    assert "data-frag" not in js.replace("data-frag 는", ""), "frag.js 의 이름을 쓰면 노드가 떨어진다"
    for needle in (".mp-slot[data-mpk]", "data-mppoll", "data-mpnow", "data-mpsrc", "data-mpel", "[data-mplive]",
                   "is-stale", "FAIL_MAX=2", "visibilityState", "setInterval(loop,1000)", "visibilitychange",
                   "credentials:'same-origin'", "'k='+encodeURIComponent(k)"):
        assert needle in js, needle
    # 1초 틱의 「째」와 서버의 꼴이 같다
    assert "+'째'" in js and "'시간 '" in js and "'분 '" in js


# ── 머지 큐 줄 · 손댈 것 · 도는 중 · 차례 자리(이슈 #2413 — 옛 요약 카드 #1217 마크 2) ─────────

def test_parse_keys_accepts_the_queue_slot():
    assert mb.parse_keys(["queue", "now", "queue", "queue:1"]) == [("queue", None)]


def test_fragment_redraws_the_queue_slot(conn):
    iid = tracker.create(conn, "기다리는", size="M")
    _req(conn, iid, state="approved", created=T0, updated=T0)
    h = mb.render_fragment(["queue", "now"], "TOK", now=T0)
    keys = re.findall(r'class="mp-slot[^"]*" data-mpk="([^"]+)" data-mppoll="(\d+)"', h)
    assert keys == [("queue", "30")]
    assert 'data-sec="lanes"' in h and 'data-sec="live"' in h


def test_queue_slot_failure_is_a_gray_band(conn, monkeypatch):
    monkeypatch.setattr(merge_queue, "live_slot_html",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("깨짐")))
    h = mb.queue_slot(conn, now=T0)
    assert 'data-mpk="queue" data-mppoll="4"' in h and "머지 진행을 못 읽었다" in h


def test_queue_fragment_has_no_forms(conn, monkeypatch):
    """조각에는 폼이 없다 — 「지금 처리」와 토큰은 화면이 그린 행 몸통 안에만 선다(이슈 #2413, 페이지 몫은
    `test_merge_queue.py::test_page_rows_have_bodies_and_keep_existing_controls`)."""
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    iid = tracker.create(conn, "기다리는", size="M")
    rid = _req(conn, iid, state="approved", created=T0, updated=T0)
    h = mb.render_fragment(["queue"], "TOK", now=T0)
    assert f'id="mq{rid}"' in h
    assert "/kick" not in h and 'name="token"' not in h


def test_merge_band_js_carries_open_rows_and_bodies():
    """조각 바꿔 끼우기가 행 몸통을 상태 서명이 같을 때만 잇고(판 1 리뷰 Minor ③), 끝나면 `mp:swapped` 를 낸다
    (이슈 #2413 판 2 — 글자 그물, 실제 동작은 점검기 ㉕)."""
    js = ui.MERGE_BAND_JS
    for needle in ("[data-mpkeep]", "data-mpsig", "template.mq-sheet", "mp:swapped", "[data-mpbody]",
                   "getAttribute('data-mpbody')==='0'", "carry(old,nu)"):
        assert needle in js, needle
    assert "_mpCarry" not in js


_BAND_HARNESS = r"""
function run(search){
  var calls = [], listeners = {};
  var at = {'data-mpk': 'queue', 'data-mpsrc': '/merge/bands', 'data-mppoll': '4', 'data-mpnow': '0'};
  var slot = {getAttribute: function(a){ return a in at ? at[a] : null; }, querySelectorAll: function(){ return []; }};
  var doc = {visibilityState: 'visible', querySelectorAll: function(s){ return s === '.mp-slot[data-mpk]' ? [slot] : []; },
             addEventListener: function(t, f){ listeners[t] = f; }};
  function fetch(u){ calls.push(u); return new Promise(function(){}); }
  new Function('window', 'document', 'location', 'fetch', 'setInterval', SRC)({}, doc, {search: search}, fetch, function(){});
  listeners.visibilitychange();
  return calls;
}
"""


def test_merge_band_fragment_url_keeps_the_peek():
    """머지 띠 4초 받기가 지금 주소의 잠시 보기(`repo=`, 이슈 #20179 판 4)를 잇는다 — 빈 값과 다른 이름은 싣지 않는다."""
    import json
    from test_sessionchat_js import _node
    got = _node(f"var SRC = {json.dumps(ui.MERGE_BAND_JS)};\n" + _BAND_HARNESS
                + "console.log(JSON.stringify([run(''), run('?repo=edge'), run('?f=x&repo=none'), run('?repo='),"
                  " run('?xrepo=a')]));")
    assert got == [["/merge/bands?k=queue"], ["/merge/bands?k=queue&repo=edge"], ["/merge/bands?k=queue&repo=none"],
                   ["/merge/bands?k=queue"], ["/merge/bands?k=queue"]]


# ── 시험 줄에서 기다리는 머지(이슈 #2669) — 띠는 시작 시각을 약속하지 않고 줄의 말을 한다 ────────────


AT = dt.datetime.fromtimestamp(NOW)
_PROMISE = ("쯤 시작", "앞에 ", "시작 시각 모름", "보통")


def _line_req(w, monkeypatch, *, came=NOW - 4 * 60, behind=True):
    """줄에 선(앞에 도는 게이트가 있는) 승인된 요청의 이슈 → `(이슈, 요청 번호)`."""
    monkeypatch.setattr(pcs, "current_board", lambda now=None: [TOWER, LG])
    front, iid = (tracker.create(w.conn, t, size="M") for t in ("앞", "줄에 선 것"))
    if behind:
        lead(w, issue=front)
    _, rid = w.merge(issue=iid, came=came)
    w.conn.execute("UPDATE merge_request SET created=?, updated=?, detail=? WHERE state='approved' AND id=?",
                   (iso(AT), iso(AT), merge_worker.LINE_WAIT, rid))
    w.conn.commit()
    return iid, rid


def _band(w, iid):
    return _text(mb.issue_slot(w.conn, iid, now=AT))


def test_a_waiting_merge_says_the_line_not_a_start_time(w, monkeypatch):
    iid, _ = _line_req(w, monkeypatch)
    t = _band(w, iid)
    assert "schedule 자동 차례" in t and "게이트 로그 시험 줄 1번째 · 같은 저장소 앞 요청을 기다림 · 4분째" in t, t
    assert not [x for x in _PROMISE if x in t], t


def test_a_called_merge_says_it_is_starting(w, monkeypatch):
    iid, _ = _line_req(w, monkeypatch, behind=False)
    w.tick()
    t = _band(w, iid)
    assert "게이트 로그 시작하는 중 · " in t and not [x for x in _PROMISE if x in t], t


@pytest.mark.parametrize("how", ["off", "unread", "held"])
def test_off_unread_and_held_bands_are_todays(w, monkeypatch, how):
    iid, rid = _line_req(w, monkeypatch)
    if how == "off":
        tracker.setting_set(w.conn, "line.on", "0")
        monkeypatch.setattr(linestate, "safe", lambda *a, **k: pytest.fail("꺼진 줄은 안 읽는다"))
    elif how == "unread":
        monkeypatch.setattr(linestate, "safe", lambda *a, **k: None)
    else:
        w.conn.execute("UPDATE merge_request SET detail='대기: 메인 체크아웃이 dirty' WHERE id=?", (rid,))
        w.conn.commit()
    (b,) = mb.issue_bands(w.conn, iid, AT)
    assert mb.band_html(b) in mb.issue_slot(w.conn, iid, now=AT)


def test_one_render_reads_the_line_once(w, monkeypatch):
    iid, _ = _line_req(w, monkeypatch)
    calls, real = [], linestate.read
    monkeypatch.setattr(linestate, "read", lambda *a, **k: calls.append(1) or real(*a, **k))
    for keys in ([f"head:{iid}", f"panel:{iid}"], [f"head:{iid}", "queue", "line"]):
        calls.clear()
        h = mb.render_fragment(keys, "T", now=AT)
        assert len(calls) == 1 and "시험 줄 1번째" in h, (keys, len(calls))


def test_the_gate_view_head_says_the_line_too(w, monkeypatch):
    _, rid = _line_req(w, monkeypatch)
    t = _text(merge_gate_view.poll(w.conn, rid, now=AT)["band_html"])
    assert "시험 줄 1번째" in t and not [x for x in _PROMISE if x in t], t
