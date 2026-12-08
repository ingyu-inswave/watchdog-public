"""작업 흐름 상세 패널·조각 갱신·머지 띠(이슈 #1082, spec 1055 §5.4 태스크 7·8).

패널 구조(칩 href, 큰 아홉 칸, 결정 카드의 `back=flow`·포커스 열쇠, 최근 기록 다섯, 작성칸), 목록 조각의 뿌리와 실패
모양, 머지 띠가 `push_pending` 을 직접 부르지 않는 것, 세 GET 라우트를 소켓으로 지나가며 잰다."""
import datetime as dt
import inspect
import re

import pytest
from helpers import LiveConsole, new_issue

import flow
import flow_view as fv
import issues
import merge_queue
import sessionlist as sl
import tracker
import ui

NOW = dt.datetime(2026, 10, 14, 15, 0, 0)


@pytest.fixture
def no_sessions(monkeypatch):
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


def _seed_panel_issue():
    """열린 결정 둘(번호 1·2 선택지), 로그 여섯, 머지 요청 하나를 가진 이슈."""
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "패널 견본 <b>굵게</b>")
        for n in range(6):
            tracker.add_log(conn, iid, f"기록 {n}")
        text = f"{tracker.DECISION_PREFIX} A 로 갈까 B 로 갈까 — 1) A 2) B"
        issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
        conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                     " VALUES (?,?,?,?,?,?,?,?,?)",
                     (iid, "", "feat-x", "develop", "", "waiting", "", "2026-10-14T14:00:00",
                      "2026-10-14T14:00:00"))
        conn.commit()
        return iid
    finally:
        conn.close()


# ── 패널(태스크 7) ──────────────────────────────────────────────────────────

def test_panel_state_chip_takes_the_word_of_a_round_that_ended(no_sessions, monkeypatch):
    iid, one = _seed_panel_issue(), flow.one
    monkeypatch.setattr(flow, "one", lambda *a, **k: dict(one(*a, **k), turn=None, ended_word="띄울 차례"))
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    assert '<span class="k">상태</span> 띄울 차례</a>' in h


def test_panel_structure(no_sessions):
    iid = _seed_panel_issue()
    code, h = fv.render_panel("TOK", iid, now=NOW)
    assert code == 200
    assert h.startswith(f'<div class="wf-panel" data-panel="{iid}">') and h.endswith("</div>")
    # 머리 — 번호, 전체 화면, 제목(이스케이프)
    assert f'href="/issues/{iid}">' in h and "전체 화면" in h
    assert "패널 견본 &lt;b&gt;굵게&lt;/b&gt;" in h and "<b>굵게</b>" not in h
    # 칩 줄은 상세의 설정 블록으로, 둘째 칸 「저장소」만 저장소 시트로(이슈 #20028)
    chips = re.findall(r'<a class="ichip" href="([^"]+)"', h)
    assert chips.pop(1) == f"/issues/{iid}#irepo" and chips and set(chips) == {f"/issues/{iid}#iset"}
    # 큰 아홉 칸 — 세션 다섯 + 머지 넷, 단계 이름이 칸 밑에
    big = h[h.index('class="wf-big"'):h.index('class="wf-stage')]
    assert re.findall(r"<b>([^<]+)</b>", big) == list(flow.SESSION_PHASES) + list(flow.MERGE_STAGES)
    assert "14:00" in big                                   # 등록 칸 밑에 요청 등록 시각
    # 상태 글과 행 동작(키 층 항목)
    stage = h[h.index('class="wf-stage'):]
    assert stage.startswith('class="wf-stage hot" data-nav-item>')
    assert "data-nav-main" in stage.split("</div>")[0]


def test_panel_chip_line_ends_with_icon_only_branch_shortcuts(no_sessions, tmp_path, monkeypatch,
                                                              code_server_base):
    """칩 줄 끝에 아이콘만 셋(이슈 #1119, spec 1113 §4.7·§4.5 규칙 1) — 이름은 `aria-label`, 아이콘은 숨김."""
    import config
    import links
    import livediff
    root = tmp_path / "edge"
    root.mkdir()
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(root))
    wt = livediff.WT("i9-feat", str(root / ".worktrees" / "i9-feat"), str(root), "develop")
    monkeypatch.setattr(links, "branch_map_for", lambda repo: {"feat-x": [wt.path]} if repo == "edge" else {})
    monkeypatch.setattr(links, "worktree_index", lambda: {wt.slug: wt})
    iid = _seed_panel_issue()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    line = h[h.index('<div class="wf-chipline">'):h.index('class="wf-big"')]
    nav = re.search(r'<div class="id-chiprow" role="navigation" aria-label="설정 요약">.*?</div>', line).group(0)
    assert "wf-sc" not in nav                       # 바로가기는 「설정 요약」 길잡이 밖, 제 이름의 묶음이다
    group = line[line.index('<span class="wf-sc" role="group" aria-label="바로가기">'):]
    links_ = re.findall(r'<a class="btn sm ghost icon" href="([^"]+)"[^>]*aria-label="([^"]+)"[^>]*>(.*?)</a>', group)
    assert [(href, name) for href, name, _f in links_] == [
        ("/code/edge/feat-x/changes?base=develop", "코드"), ("/o/i9-feat", "code-server"),
        ("/live/i9-feat", "관전")]
    for (_h, _n, face), ic in zip(links_, ("difference", "edit", "remove_red_eye")):
        assert face == f'<span class="msr" aria-hidden="true">{ic}</span>'         # 글 없음


def test_panel_without_a_branch_has_no_shortcut_group(no_sessions):
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "브랜치 없는 이슈")
    finally:
        conn.close()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    assert 'class="wf-sc"' not in h


def _open_decision_ids(iid):
    conn = tracker.connect()
    try:
        return [int(r["id"]) for r in tracker.decisions(conn, iid, state="open")]
    finally:
        conn.close()


def _boards(h):
    return re.findall(r'<section class="wf-dec" data-dp-root data-ask-iid="\d+" aria-label="열린 결정">(.*?)</section>', h, re.S)


def test_panel_decision_area_is_the_shared_decision_board(no_sessions):
    """열린 결정 자리는 지금 화면과 같은 공유 결정 판(#2280 판단 42·64, 이슈 #2344 판 4) — 옛 결정 카드(`.drow`·결정마다
    폼)가 아니라 폼 하나(`form.dp`, `back=flow`) · 판 줄(밀어 두기·결정 화면에서 보기 — 패널엔 「전체 화면」이 있어 이슈 열기는
    없다) · 보이는 주 단추(`[data-dp-go]`, 숨은 `.rp-acts` 밖)다. 뿌리 `[data-dp-root]` 를 decpanel.js 가 원본으로 받는다."""
    import decision_panel
    iid = _seed_panel_issue()
    (did,) = _open_decision_ids(iid)
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    assert 'id="idec"' not in h and "drow" not in h
    (board,) = _boards(h)
    form = re.search(r'<form class="dp" data-dkey="dec-(\d+)" data-iid="(\d+)"[^>]*>(.*?)</form>', board, re.S)
    assert form and form.group(1) == form.group(2) == str(iid)
    assert ui.hidden("back", flow.BACK) in form.group(3) and ui.hidden("token", "TOK") in form.group(3)
    assert f'name="d{did}_opt" value="1"' in board and f'name="d{did}_opt" value="2"' in board
    # 판 줄과 주 단추는 보인다 — 숨은 행 → 판 묶음이 아니다
    assert "rp-acts" not in board and " hidden" not in board.split("</form>", 1)[1]
    lines = board[board.index('<div class="wf-dl">'):board.index('<div class="wf-dgo">')]
    assert f'action="/decisions/{did}/defer"' in lines and ui.hidden("back", flow.BACK) in lines
    assert f'href="/decisions?d={did}"' in lines and "이슈 열기" not in lines
    go = re.search(r'<div class="wf-dgo">(<button[^>]*>.*?</button>)</div>$', board).group(1)
    assert go == decision_panel.go(iid, _decision_rows(iid))
    assert f'data-dp-go data-dkey="dec-{iid}"' in go
    # 결정은 최근 기록 위, 리포트 덩이 아래
    assert h.index('class="wf-stage') < h.index('class="wf-dec"') < h.index('<form class="wf-plog"')


def _decision_rows(iid):
    conn = tracker.connect()
    try:
        return tracker.decisions(conn, iid, state="open")
    finally:
        conn.close()


def test_panel_board_marks_all_deferred_decisions(no_sessions):
    """모두 밀어 둔 결정이면 판 머리에 그 표지, 줄은 「되올리기」(`on=0`)."""
    iid = _seed_panel_issue()
    (did,) = _open_decision_ids(iid)
    conn = tracker.connect()
    try:
        tracker.defer_decision(conn, did, True)
        conn.commit()
    finally:
        conn.close()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    (board,) = _boards(h)
    assert 'class="dp-snz"' in board and "되올리기" in board and ui.hidden("on", "0") in board


def test_panel_without_open_decisions_has_no_board(no_sessions):
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "결정 없는 이슈")
    finally:
        conn.close()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    assert "data-dp-root" not in h and "data-dp-go" not in h


def test_panel_stage_carries_the_row_menu_with_flow_extras(no_sessions, monkeypatch):
    """목록 행의 ⋯ 이 보이지 않게 되어(판 4) 같은 행 메뉴를 패널 상태 줄의 행 동작 옆에 단다 — 흐름 전용 인자(회차 bg,
    브랜치 바로가기)도 목록 행과 같게 넘긴다."""
    iid = _seed_panel_issue()
    real_one = flow.one
    seen = {}

    def one(conn, i, **kw):
        r = real_one(conn, i, **kw)
        r.update(next_bg="abcd1234", shortcuts=[("코드", "/code/x", "difference")])
        return r

    def spy(r, token, back, **kw):
        seen.update(iid=r["id"], token=token, back=back, **kw)
        return '<details class="rowmenu">SPY</details>'

    monkeypatch.setattr(flow, "one", one)
    monkeypatch.setattr(issues, "_row_menu", spy)
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    assert seen == {"iid": iid, "token": "TOK", "back": "/issues", "round_bg": "abcd1234",
                    "shortcuts": [("코드", "/code/x", "difference")], "turn": None}
    stage = h[h.index('class="wf-stage'):]
    stage = stage[:stage.index("</div>")]
    assert stage.endswith('<details class="rowmenu">SPY</details>')
    assert stage.index("data-nav-main") < stage.index("rowmenu")


def test_panel_stage_row_menu_is_the_real_menu(no_sessions):
    iid = _seed_panel_issue()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    stage = h[h.index('class="wf-stage'):h.index('class="wf-dec"')]
    assert '<details class="rowmenu">' in stage and f'action="/issues/{iid}/state"' in stage


def test_panel_shows_last_five_timeline_events(no_sessions):
    iid = _seed_panel_issue()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    tl = h[h.index('<div class="tl"'):h.index('<form class="wf-plog"')]
    assert tl.count('class="tli') == fv.PANEL_EVENTS
    assert "기록 0" not in tl and "기록 5" in tl              # 꼬리 다섯(등록·앞 기록은 밖)
    assert "tlmore" not in tl                                  # 접이 없이 다섯


def test_panel_log_form_returns_to_flow(no_sessions):
    iid = _seed_panel_issue()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    form = h[h.index('<form class="wf-plog"'):]
    assert f'action="/issues/{iid}/log" method="post"' in form
    assert ui.hidden("back", flow.BACK) in form and 'name="text"' in form


def test_panel_for_chain_member_draws_the_representative_and_member_decisions(no_sessions):
    conn = tracker.connect()
    try:
        root = new_issue(conn, "뿌리")
        child = new_issue(conn, "후속")
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (root, child))
        conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", ("2026-10-01T10:00:00", root))
        conn.commit()
        text = f"{tracker.DECISION_PREFIX} 뿌리의 물음 — 1) 예 2) 아니오"
        issues.decision_from_log(conn, root, tracker.add_log(conn, root, text), text)
        conn.commit()
    finally:
        conn.close()
    _code, h = fv.render_panel("TOK", root, now=NOW)
    assert f'data-panel="{child}"' in h                      # 표시 행은 말단 미완 이슈
    # 결정 판은 결정이 있는 구성원 이슈의 것이다 — 보내기 단위(accept-proposals)가 이슈 하나라 판의 열쇠·폼이 그 이슈다
    (board,) = _boards(h)
    assert f'data-dkey="dec-{root}" data-iid="{root}"' in board and f'data-dp-go data-dkey="dec-{root}"' in board


def test_panel_missing_issue_is_404_with_same_root(no_sessions):
    code, h = fv.render_panel("TOK", 987654, now=NOW)
    assert code == 404 and h.startswith('<div class="wf-panel" data-panel="987654">')
    assert 'class="alert"' in h and 'href="/issues/987654#info"' in h


def test_panel_failure_is_alert_not_exception(monkeypatch):
    def boom(conn, iid, now=None, **kw):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(flow, "one", boom)
    code, h = fv.render_panel("TOK", 5, now=NOW)
    assert code == 200 and 'class="alert"' in h and "깨짐" in h


def test_big_cells_times_and_words():
    row = {"free": False, "prior_fails": 1, "arcs_none": "",
           "slices": [flow._cell(n, st) for n, st in zip(flow.SESSION_PHASES, "ddcuu")],
           "arcs": flow.arcs_of({"state": "running"}), "center": "",
           "evidence": {"설계": "2026-10-14T09:10:00", "계획": "2026-10-13T18:05:00"},
           "req": {"state": "running", "created": "2026-10-14T13:00:00", "updated": "2026-10-14T13:20:00"}}
    h = fv.big_cells(row, now=NOW)
    smalls = re.findall(r"<small>([^<]*)</small>", h)
    assert smalls[:5] == ["09:10", "10-13 18:05", "하는 중", "아직", "아직"]
    assert smalls[5:] == ["끝남", "13:00", "13:20", "아직"]
    assert '<b class="wf-n">1</b>' in h                      # 앞선 실패 수는 진행 칸에


def test_flow_one_returns_none_for_missing_and_keeps_old_done_row(no_sessions):
    conn = tracker.connect()
    try:
        assert flow.one(conn, 987654, now=NOW) is None
        iid = new_issue(conn, "옛날에 닫힘")
        conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?", ("2026-09-01T10:00:00", iid))
        conn.commit()
        r = flow.one(conn, iid, now=NOW)
        assert r is not None and r["iid"] == iid and r["bucket"] == "done"
    finally:
        conn.close()


def test_panel_of_a_closed_parent_shows_its_followups_block(no_sessions):
    """닫힌 부모 A + 열린 자식 B — 패널은 A 자신의 예외 행(판단 13)이고, 리포트 덩이 바로 뒤에 「후속」 덩이(판단 36)와
    「세션 n번 띄움 · 나: …」 한 줄(판단 8)이 선다. 리포트 덩이는 하나뿐이다."""
    conn = tracker.connect()
    try:
        a, b = new_issue(conn, "부모"), new_issue(conn, "후속 <i>기울임</i>")
        conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (a, b))
        conn.execute("UPDATE issue SET state='done', done_at=? WHERE id=?",
                     ((NOW - dt.timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S"), a))
        conn.execute("INSERT INTO issue_session(issue_id, tmux, claude_sid, created) VALUES (?,?,?,?)",
                     (a, "t", "abcdef1234", "2026-10-14T09:00:00"))
        conn.execute("INSERT INTO issue_session_chat(issue_id, sid, mid, mode, text, created) VALUES (?,?,?,?,?,?)",
                     (a, "abcdef1234", "m1", "send", "이어서 <b>해</b>", "2026-10-14T10:00:00"))
        conn.commit()
    finally:
        conn.close()
    code, h = fv.render_panel("TOK", a, now=NOW)
    assert code == 200 and h.startswith(f'<div class="wf-panel" data-panel="{a}">')
    fub = h[h.index('<div class="pk-rb wf-fub">'):]
    fub = fub[:fub.index("</div>") + 6]
    assert '<h3 class="pk-sh">후속 <span class="pk-c">1</span></h3>' in fub
    assert f'href="/issues/{b}"' in fub and '<span class="nw-k st-warn">대기 · 띄운 적 없음</span>' in fub
    assert "후속 &lt;i&gt;기울임&lt;/i&gt;" in fub and "<i>기울임</i>" not in fub
    assert '<p class="pk-note">세션 1번 띄움 · 나: 이어서 &lt;b&gt;해&lt;/b&gt;</p>' in fub
    assert h.count('<h3 class="pk-sh">리포트') == 1 and h.index('<h3 class="pk-sh">리포트') < h.index("wf-fub")


def test_panel_of_an_open_row_has_only_the_session_line(no_sessions):
    iid = _seed_panel_issue()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    assert "wf-fub" not in h and '<p class="pk-note wf-sess">세션 0번 띄움</p>' in h


# ── 목록 조각(태스크 8) ─────────────────────────────────────────────────────

def test_list_fragment_root_is_the_list_with_counts(monkeypatch):
    rows = flow.rows([{"id": 1, "title": "t", "state": "open", "tags": "", "done_at": None}], [], [], {},
                     today="2026-10-14", now=NOW)
    monkeypatch.setattr(flow, "build", lambda conn, now=None: (rows, [("알림 제목", "사유", "")], "<p>낡음</p>"))
    h = fv.render_list_fragment("TOK")
    assert h.startswith('<div class="wf-list lite" data-pane="list" aria-label="작업 목록" '
                        'data-sub="내 차례 0 · 진행 중 0 · 예약 0 · 최근 끝남 0 · 대기 1">')
    assert "알림 제목" in h and "<p>낡음</p>" in h and 'data-key="issue-1"' in h
    assert "<html" not in h and "<script" not in h


def test_list_fragment_failure_is_alert_shaped(monkeypatch):
    def boom(conn, now=None):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(flow, "build", boom)
    h = fv.render_list_fragment("TOK")
    assert h.startswith('<div class="alert">') and "깨짐" in h and 'data-pane="list"' not in h


def test_flow_page_has_no_meta_refresh_and_carries_flow_js(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None: ([], [], ""))
    h = fv.render_page("TOK")
    assert 'http-equiv="refresh"' not in h
    assert f"<script>{ui.FLOW_JS}</script>" in h
    assert 'data-frag="/merge/strip"' not in h and fv.DETAIL_SLOT in h      # 머지 띠는 이슈 화면에서 뺐다(이슈 #2344)


def test_flow_page_carries_the_decision_board_scripts_after_the_engine(monkeypatch):
    """패널 결정 판(이슈 #2344 판 4) — 결정 판 클라이언트(decpanel)와 「방금 처리」 기록(recent_done)을 싣는다. 판은 유예
    엔진(swipe)을 쓰니 그 뒤다. 행 → 판 부품(rowpanel)은 싣지 않는다 — 데스크톱에 `aside#rp-panel` 이 뜨면 안 된다."""
    monkeypatch.setattr(flow, "build", lambda conn, now=None: ([], [], ""))
    h = fv.render_page("TOK")
    at = {k: h.index(f"<script>{getattr(ui, k)}</script>") for k in ("SWIPE_JS", "RECENT_DONE_JS", "DECPANEL_JS")}
    assert at["SWIPE_JS"] < at["RECENT_DONE_JS"] < at["DECPANEL_JS"]
    assert str(ui.ROWPANEL_JS) not in h


def test_refused_mark_on_issues_is_still_the_turn_view(no_sessions):
    """패널 결정 판의 「제안대로」가 거절된 결정을 품으면 서버는 `/issues?nx=refused` 로 돌려보낸다(`flow.FLOW_REFUSED_LOC`) —
    그 주소도 차례별 보기다(상태별 목록으로 새지 않는다)."""
    with LiveConsole() as c:
        s, body = c.get(flow.FLOW_REFUSED_LOC)
        assert s == 200 and 'data-pane="list"' in body and 'data-pane="ilist"' not in body


# ── 머지 띠(태스크 8) ──────────────────────────────────────────────────────

def test_render_strip_reads_only_the_cached_push_count(monkeypatch):
    def direct(*a, **k):
        raise AssertionError("render_strip 이 push_pending 을 직접 불렀다")
    monkeypatch.setattr(merge_queue, "push_pending", direct)
    monkeypatch.setattr(merge_queue, "push_repos", lambda: ["edge", "claude"])
    monkeypatch.setattr(merge_queue, "push_spec", lambda k: {"how": "direct" if k == "claude" else "batch"})
    monkeypatch.setattr(merge_queue, "_repo_label", lambda k: {"edge": "EdgeSquare", "claude": "claude-home"}[k])
    seen = []
    monkeypatch.setattr(merge_queue, "push_pending_cached", lambda k: (seen.append(k), (3, "") if k == "edge"
                                                                     else (0, ""))[1])
    h = merge_queue.render_strip("TOK")
    assert seen == ["edge", "claude"]
    assert h.startswith('<div class="wf-strip" data-slot="merge-strip"')
    assert "EdgeSquare" in h and "claude-home" in h
    pushes = re.findall(r'<form class="wf-af" action="/merge/push"[^>]*>(.*?)</form>', h, re.S)
    assert len(pushes) == 1 and ui.hidden("repo", "edge") in pushes[0]      # 0건 저장소엔 단추가 없다
    # 소스에도 직접 부름이 없다(캐시 판만)
    src = inspect.getsource(merge_queue.render_strip)
    assert "push_pending_cached(" in src and not re.search(r"push_pending\(", src)
    assert "running_push_session" not in src.split('"""')[-1] and "push_window" not in src.split('"""')[-1]


def test_render_strip_counts_toggle_and_halt(monkeypatch):
    monkeypatch.setattr(merge_queue, "push_repos", lambda: [])
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "x")
        for st in ("waiting", "approved", "approved", "running"):
            conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated)"
                         " VALUES (?,?,?,?,?,?,?,?,?)", (iid, "", "b", "develop", "", st, "", "t", "t"))
        conn.commit()
        tracker.setting_set(conn, "merge.auto", "0")
    finally:
        conn.close()
    h = merge_queue.render_strip("TOK")
    assert "승인 대기 <b>1</b> · 등록, 자동 차례 <b>2</b> · 진행 <b>1</b>" in h
    toggle = re.search(r'<form class="wf-af" action="/merge/auto"[^>]*>(.*?)</form>', h, re.S).group(1)
    assert ui.hidden("to", "1") in toggle and ui.hidden("back", flow.BACK) in toggle and "자동 처리로" in toggle


def test_strip_halt_banner_and_failure_shape():
    h = fv.strip("T", auto=True, halts=[("EdgeSquare", "게이트 red")])
    assert 'class="wf-halt" href="/merge"' in h and "EdgeSquare 큐 정지" in h
    f = fv.strip_fail("db 잠김")
    assert f.startswith('<div class="wf-strip" data-slot="merge-strip"') and 'class="alert"' in f


def test_auto_toggle_back_flow_returns_to_issues():
    assert merge_queue.handle_auto_toggle({"to": ["1"], "back": ["flow"]})[2] == "/issues"
    assert merge_queue.handle_auto_toggle({"to": ["1"]})[2] == "/merge"
    assert merge_queue.handle_auto_toggle({"to": ["1"], "back": ["https://evil"]})[2] == "/merge"


# ── 라우트(소켓) ────────────────────────────────────────────────────────────

def test_routes_through_the_socket(monkeypatch, no_sessions):
    monkeypatch.setattr(merge_queue, "push_repos", lambda: [])
    iid = _seed_panel_issue()
    with LiveConsole() as c:
        s, body = c.get("/issues/flow")
        assert s == 200 and body.startswith('<div class="wf-list lite" data-pane="list"')
        s, body = c.get(f"/issues/{iid}/panel")
        assert s == 200 and body.startswith(f'<div class="wf-panel" data-panel="{iid}">')
        s, body = c.get("/issues/987654/panel")
        assert s == 404 and body.startswith('<div class="wf-panel" data-panel="987654">')
        s, body = c.get("/merge/strip")
        assert s == 200 and body.startswith('<div class="wf-strip" data-slot="merge-strip"')
        s, _body = c.get(f"/issues/{iid}/panel/x")
        assert s == 404


def test_panel_without_now_borrows_the_session_list_cache(monkeypatch):
    """시각을 안 준 호출(라우트)은 세션 목록 10초 캐시를 빌린다 — `now` 를 채워 넘기면 캐시를 건너뛰어 패널마다 세션
    목록을 새로 조립한다(사본 콘솔 실측 0.7초, 캐시 적중 0.03초)."""
    seen = []
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (seen.append(now), (([], [], 0), ""))[1])
    iid = _seed_panel_issue()
    fv.render_panel("TOK", iid)
    assert seen == [None]
