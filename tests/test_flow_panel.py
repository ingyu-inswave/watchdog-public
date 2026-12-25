"""작업 흐름 상세 패널·조각 갱신·머지 띠(이슈 #1082, spec 1055 §5.4 태스크 7·8).

판 구조(머리, 줄, 바닥의 채운 단추, 결정 판의 `back=flow`, 최근 기록 다섯, 단계 — 줄의 조건과 차례는 test_flow_lines.py), 목록 조각의 뿌리와 실패
모양, 머지 띠가 `push_pending` 을 직접 부르지 않는 것, 세 GET 라우트를 소켓으로 지나가며 잰다."""
import datetime as dt
import inspect
import json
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
import view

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

def test_panel_structure(no_sessions):
    """굴리는 몸과 붙박이 바닥 — 머리(번호 · 꼬리 글 · 닫기, 제목), 결정, 줄, 최근 기록, 단계 차례이고 바닥에는 채운 단추 하나다."""
    iid = _seed_panel_issue()
    code, h = fv.render_panel("TOK", iid, now=NOW)
    assert code == 200
    assert h.startswith(f'<div class="wf-panel" data-panel="{iid}" data-pri="answer"><div class="wf-pb" data-wf-body><div class="wf-dh">')
    head = h[:h.index('class="wf-dec"')]
    # 머리는 번호와 닫기, 단계 낱말·까닭은 제목 아래 값 표(이슈 #20284 S4) — 견본은 머지 요청이 걸려 있어 「머지」
    assert f'<p class="wf-dm"><span class="id">#{iid}</span></p>{fv.PANEL_X}' in head
    vt = head[head.index('<dl class="wf-vt">'):head.index("</dl>")]
    assert "<b>머지</b>" in vt and '<span class="nw-k st-warn">' in vt
    assert '<h2 class="wf-dt">패널 견본 &lt;b&gt;굵게&lt;/b&gt;</h2>' in head and "<b>굵게</b>" not in h
    marks = ['class="wf-dt"', 'class="wf-dec"', 'class="wf-ls"', ">최근 기록<", ">이 이슈의 단계<", ">이번 회차가 한 일<",
             'class="wf-big"', "data-wf-foot"]
    assert [h.index(m) for m in marks] == sorted(h.index(m) for m in marks)
    # 단계 — 세션 다섯 + 머지 넷, 처음 시각은 올림 글
    big = h[h.index('class="wf-big"'):h.index("data-wf-foot")]
    assert re.findall(r"</i>([^<]+)</span>", big) == list(flow.SESSION_PHASES) + list(flow.MERGE_STAGES)
    assert re.search(r'title="등록 [^"]*14:00"', big)
    # 행이 가는 곳이 채운 단추면 바닥에 그 링크 하나
    conn = tracker.connect()
    try:
        plain = new_issue(conn, "결정 없는 이슈")
    finally:
        conn.close()
    _code, h = fv.render_panel("TOK", plain, now=NOW)
    foot = h[h.index("data-wf-foot"):]
    assert foot.count("<a ") == 1 and f'data-wf-pri href="/issues/{plain}#info"' in foot and "data-pri" not in h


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
    lines = board[board.index('<div class="wf-dl">'):board.index('<div class="wf-dgo pri">')]
    assert f'action="/decisions/{did}/defer"' in lines and ui.hidden("back", flow.BACK) in lines
    assert f'href="/decisions?d={did}"' in lines and "이슈 열기" not in lines
    go = re.search(r'<div class="wf-dgo pri">(<button[^>]*>.*?</button>)</div>$', board).group(1)
    assert go == decision_panel.go(iid, _decision_rows(iid))
    assert f'data-dp-go data-dkey="dec-{iid}"' in go
    # 결정은 줄 위
    assert h.index('class="wf-dec"') < h.index('class="wf-ls"') < h.index(">최근 기록<")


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


def test_panel_shows_last_five_timeline_events(no_sessions):
    iid = _seed_panel_issue()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    tl = h[h.index('<div class="tl"'):h.index(">이 이슈의 단계<")]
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
        first = new_issue(conn, "처음")                     # 일이 안 끝난 처음 이슈는 제 행이라(이슈 #20657) 접힌 것은 가운데 이슈다
        root = new_issue(conn, "뿌리")
        child = new_issue(conn, "후속")
        for up, down in ((first, root), (root, child)):
            conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (up, down))
        conn.execute("UPDATE issue SET state='done', done_at=? WHERE id IN (?,?)", ("2026-10-01T10:00:00", first, root))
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


def test_panel_head_value_table(no_sessions):
    """판 머리 — 제목 바로 아래 값 표(이슈 #20284 S4)이고 `.wf-dm` 문단은 번호뿐이다(꼬리 글이 머리와 값 표에 두 번 서지 않는다)."""
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "값 표 견본")
        tracker.add_log(conn, iid, "기록")
    finally:
        conn.close()
    code, h = fv.render_panel("TOK", iid, now=NOW)
    assert code == 200 and "data-fail" not in h
    dm = re.search(r'<p class="wf-dm"[^>]*>(.*?)</p>', h, re.S)
    assert dm.group(0) == f'<p class="wf-dm"><span class="id">#{iid}</span></p>'
    assert f'<h2 class="wf-dt">값 표 견본</h2><dl class="wf-vt">' in h and h.count('class="wf-vt"') == 1
    assert 'class="wf-swk"' not in h and 'class="wf-wk"' not in h


def test_panel_missing_issue_is_404_with_same_root(no_sessions):
    code, h = fv.render_panel("TOK", 987654, now=NOW)
    assert code == 404 and h.startswith('<div class="wf-panel" data-panel="987654" data-fail>')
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
    tips = re.findall(r'<span class="wf-bc" title="([^"]*)">', h)
    assert tips == ["설계 · 끝남 · 09:10", "계획 · 끝남 · 10-13 18:05", "구현 · 하는 중", "리뷰 · 아직", "리포트 · 아직",
                    "대기 · 끝남", "등록 · 끝남 · 13:00", "진행 · 하는 중 · 앞선 실패 1 · 13:20", "완료 · 아직"]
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


def test_panel_of_a_closed_parent_offers_its_followups(no_sessions):
    """닫힌 부모 A + 열린 자식 B — 판은 A 자신의 예외 행(판단 13)이고, 후속마다 줄 하나, 제목 아래 「세션 n번 띄움 · 나: …」 한 줄(판단 8)이다."""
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
    assert code == 200 and h.startswith(f'<div class="wf-panel" data-panel="{a}" data-dec-none>')
    line = re.search(rf'<a data-pl="fu-{b}"[^>]* href="/issues/{b}#launch">(.*?)</a>', h).group(1)
    assert f"후속 #{b} 띄우러 가기" in line and "<small>후속 &lt;i&gt;기울임&lt;/i&gt;</small>" in line and "<i>기울임</i>" not in h
    assert '<p class="wf-si">세션 1번 띄움 · 나: 이어서 &lt;b&gt;해&lt;/b&gt;</p>' in h


# ── 목록 조각(태스크 8) ─────────────────────────────────────────────────────

def test_list_fragment_root_is_the_list_with_counts(monkeypatch):
    rows = flow.rows([{"id": 1, "title": "t", "state": "open", "tags": "", "done_at": None}], [], [], {},
                     today="2026-10-14", now=NOW)
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (rows, [("알림 제목", "사유", "")], "<p>낡음</p>"))
    import changes
    monkeypatch.setattr(changes, "stamp", lambda: ("bt", 7))
    h = fv.render_list_fragment("TOK")
    # 뿌리 여는 꼬리표의 속성 차례는 재지 않는다 — web/flow.js `refreshList` 는 뿌리를 `matches('[data-pane=list]')`·`getAttribute('data-sub')`
    # 로 읽는다. 제목 줄 수(`style="--row-title-lines:N"`, 이슈 #20284) 같은 속성이 더 붙어도 뿌리와 수는 그대로여야 한다
    root = re.match(r"<div ([^>]*)>", h)
    assert root, h[:80]
    attrs = dict(re.findall(r'([a-z-]+)="([^"]*)"', root.group(1)))
    assert attrs["class"] == "wf-list lite" and attrs["data-pane"] == "list" and attrs["aria-label"] == "작업 목록"
    assert attrs["data-sub"] == "내 차례 0 · 진행 중 0 · 기다림 0 · 최근 끝남 0 · 대기 1"
    assert attrs["data-unpicked"] == "0" and attrs["data-mis"] == "0"          # 머리 링크를 고치는 두 수(#20179 판 5 작업 2)
    assert attrs["data-tab"] == "work" and root.group(1).count("data-tabcount='{\"work\":[0,0],\"mine\":[0,0],\"done\":[0,0]}'") == 1
    assert attrs["data-fresh-seq"] == "7" and attrs["data-fresh-boot"] == "bt"   # 제 쓰기 표에 돌려줄 번호(#20326)
    assert "알림 제목" in h and "<p>낡음</p>" in h and 'data-key="issue-1"' in h
    assert "<html" not in h and "<script" not in h


def test_list_fragment_failure_is_alert_shaped(monkeypatch):
    def boom(conn, now=None, **kw):
        raise RuntimeError("깨짐")
    monkeypatch.setattr(flow, "build", boom)
    h = fv.render_list_fragment("TOK")
    assert h.startswith('<div class="alert">') and "깨짐" in h and 'data-pane="list"' not in h


def test_flow_page_has_no_meta_refresh_and_carries_flow_js(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: ([], [], ""))
    h = fv.render_page("TOK")
    assert 'http-equiv="refresh"' not in h
    assert f"<script>{ui.FLOW_JS}</script>" in h
    assert 'data-frag="/merge/strip"' not in h and fv.DETAIL_SLOT in h      # 머지 띠는 이슈 화면에서 뺐다(이슈 #2344)


def test_flow_page_carries_the_decision_board_scripts_after_the_engine(monkeypatch):
    """패널 결정 판(이슈 #2344 판 4) — 결정 판 클라이언트(decpanel)와 「방금 처리」 기록(recent_done)을 싣는다. 판은 유예
    엔진(swipe)을 쓰니 그 뒤다. 행 → 판 부품(rowpanel)은 싣지 않는다 — 데스크톱에 `aside#rp-panel` 이 뜨면 안 된다."""
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: ([], [], ""))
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


def _lock_auto(conn):
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES('team.srv.cs.merge.auto', ?, 't')",
                 (json.dumps({"value": "1", "mode": "lock", "by": "a", "at": "t", "seq": 1}),))
    conn.commit()


def test_render_strip_locked_turns_the_toggle_off_and_links_to_the_setting(monkeypatch):
    """팀이 「머지 큐 자동 실행」을 잠갔으면(이슈 #20575) 토글 단추가 꺼지고 곁에 「팀이 잠갔다 — 설정에서 보기」. 안 잠겼으면 종전 그대로."""
    monkeypatch.setattr(merge_queue, "push_repos", lambda: [])
    plain = merge_queue.render_strip("TOK")
    assert "disabled" not in plain and "tlock" not in plain
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "merge.auto", "0")
        _lock_auto(conn)
        got = merge_queue.render_strip("TOK")
    finally:
        conn.close()
    toggle = re.search(r'<form class="wf-af" action="/merge/auto"[^>]*>(.*?)</form>(.*?)</span>', got, re.S)
    assert 'class="btn ghost sm" disabled' in toggle.group(1) and toggle.group(2) == view.lock_link("merge.auto")
    assert 'href="/settings?at=merge.auto"' in got and "팀이 잠갔다 — 설정에서 보기" in got
    assert got.replace(" disabled", "").replace(view.lock_link("merge.auto"), "") .count("<button") == plain.count("<button")


def test_strip_unlocked_html_is_byte_identical():
    assert fv.strip("T", auto=True) == fv.strip("T", auto=True, lock="")
    assert " disabled" not in fv.strip("T", auto=False)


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
        assert s == 200 and body.startswith(f'<div class="wf-panel" data-panel="{iid}" ')
        s, body = c.get("/issues/987654/panel")
        assert s == 404 and body.startswith('<div class="wf-panel" data-panel="987654" data-fail>')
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


# ── 판에서 한 일의 되돌리기(이슈 #20145 작업 4, 판단 41·42) ───────────────────────

def _doing_issue():
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "되돌리기 견본")
        conn.execute("UPDATE issue SET state='doing' WHERE id=?", (iid,))
        conn.commit()
        return iid, flow.one(conn, iid, now=NOW)
    finally:
        conn.close()


def test_panel_action_forms_carry_what_undo_needs(no_sessions):
    """완료·상태 폼은 그릴 때의 상태(`data-wf-was`)를 달아 web/flow.js 가 `was`·`end`·`undo_any` 를 실어 보낸다. 고정 폼은 차례를 주고받는
    JSON 길(`/talk/pin`)을 달고, 스크립트가 없을 때 내는 폼 길(`/pin`)은 그대로다. 폰 시트 줄도 같은 폼이다."""
    iid, row = _doing_issue()
    for phone in (False, True):
        lines = dict(fv.panel_lines(row, token="T", phone=phone))
        assert re.search(rf'<form data-pl="done" action="/issues/{iid}/state" method="post" data-wf-was="doing">', lines["done"])
        assert 'name="state" value="done"' in lines["done"] and 'name="end"' not in lines["done"]
        assert re.search(rf'<form data-pl="state" [^>]*action="/issues/{iid}/state" [^>]*data-wf-was="doing"', lines["state"])
        assert re.search(rf'<form data-pl="pin" action="/issues/{iid}/pin" method="post" data-wf-json="/issues/{iid}/talk/pin">',
                         lines["pin"])
        assert "data-wf-" not in lines["next"]                     # 「다음으로」는 되돌리기가 없다 — 폼 그대로 낸다


def _day(n):
    return (dt.date.today() + dt.timedelta(days=n)).isoformat()


def test_archive_and_unarchive_answer_json_with_the_way_back(no_sessions):
    """`fmt=json` 이면 보관·해제가 `{ok, said, archived, undo, undo_to}` 로 답한다. 보관의 되돌리기는 해제, 해제의 되돌리기는 앞 기한으로 다시
    보관이다(판단 42). 주소는 접두를 품은 `ui.addr` 이다. `fmt` 가 없으면 종전처럼 `back` 으로 302 다."""
    import json
    iid, _row = _doing_issue()
    code, body, loc = issues.handle_archive(iid, {"until": [_day(7)], "fmt": ["json"]})
    j = json.loads(body)
    assert (code, loc) == (200, "") and j["ok"] and j["archived"] is True and j["undo"] == {}
    assert j["undo_to"] == f"/issues/{iid}/unarchive" and _day(7)[5:] in j["said"]
    code, body, loc = issues.handle_unarchive(iid, {"fmt": ["json"]})
    j = json.loads(body)
    assert (code, loc) == (200, "") and j["ok"] and j["archived"] is False
    assert j["undo"] == {"until": _day(7)} and j["undo_to"] == f"/issues/{iid}/archive"
    conn = tracker.connect()
    try:
        assert not tracker.get(conn, iid)["archived_until"]
    finally:
        conn.close()
    assert issues.handle_archive(iid, {"until": [_day(7)], "back": ["/issues"]})[::2] == (200, "/issues")
    assert issues.handle_unarchive(iid, {"back": ["/issues"]})[::2] == (200, "/issues")


def test_archive_refusals_answer_json_and_change_nothing(no_sessions):
    """거절은 `{ok: false, said}` 이고 아무것도 안 바꾼다 — 화면은 그 글을 알림으로 세우고 행과 판을 그대로 둔다. 보관 중이 아닌 것을
    해제하면 그새 바뀐 것이다(409)."""
    import json
    iid, _row = _doing_issue()
    code, body, _ = issues.handle_archive(iid, {"until": [_day(0)], "fmt": ["json"]})
    assert code == 400 and json.loads(body)["ok"] is False and "보관하지 못했다" in json.loads(body)["said"]
    code, body, _ = issues.handle_unarchive(iid, {"fmt": ["json"]})
    assert code == 409 and json.loads(body)["ok"] is False and "보관 중이 아니다" in json.loads(body)["said"]
    code, body, _ = issues.handle_archive(987654, {"until": [_day(7)], "fmt": ["json"]})
    assert code == 404 and json.loads(body)["ok"] is False
    conn = tracker.connect()
    try:
        assert not tracker.get(conn, iid)["archived_until"]
    finally:
        conn.close()


# ── 「내가 할 일」 행의 판(이슈 #20152 판 1 작업 4) ─────────────────────────────

def _mine_row(iid=6, state="open", **kw):
    import mine_view
    from test_flow_view import _me
    import test_flow
    issue = _me(iid, state, **kw)
    (r,) = test_flow._rows([issue])
    assert fv.tab_of(r) == "mine"
    r["mb"] = mine_view.item_of(r, NOW.date(), rec=issue)
    return r


def test_mine_panel_move_line():
    """「내가 할 일」 행 판 — 설정 묶음 맨 앞 「옮기기」 줄(단추 넷, 구획 이름 차례, 지금 칸이 눌림), 바닥 채운 단추는 「완료」. 작업 탭 행
    판은 지금과 같다."""
    import mine
    r = _mine_row(6, tags=mine.TAG_WAIT)
    lines = fv.panel_lines(r, token="T")
    keys = [k for k, _h in lines]
    assert keys == ["info", "launch", "move", "wdays", "pin", "next", "recheck", "archive", "state", "edit", "log"]   # `wdays` — 매주 켜는 줄(판 3)
    assert fv.LINE_GROUP["move"] == fv.LINE_GROUP["pin"] == 4
    move = dict(lines)["move"]
    btns = re.findall(r'<button type="button" data-mine-to="(\w+)" data-iid="6" data-was="([0-9a-f]+)"'
                      r' aria-pressed="(true|false)"([^>]*)>([^<]+)</button>', move)
    assert [(b[0], b[4]) for b in btns] == [("now", "지금 할 것"), ("wait", "기다리는 것"), ("todo", "할 일"), ("decide", "정할 것")]
    assert [b[2] for b in btns] == ["false", "true", "false", "false"] and {b[1] for b in btns} == {r["mb"]["was"]}
    assert "disabled" not in btns[1][3] and 'title="여기 있다"' in btns[1][3]      # 지금 칸 — 포커스가 서게 꺼지지 않는다
    assert "swap_horiz" in move and 'data-pl="move"' in move
    key, pri = fv.panel_primary(r, token="T")
    assert key == "done" and re.search(r'<form data-pl="done" action="/issues/6/state" method="post" data-wf-was="open" data-wf-pri>', pri)
    assert 'name="state" value="done"' in pri and ">완료</button>" in pri.replace(ui.icon("check") + " ", "")
    # 팀 이슈 — 갈래 칸은 꺼지고 까닭을 올림 글로
    r["mb"] = dict(r["mb"], team=True)
    r["mb"]["mv"] = mine.move_table(r["mb"], NOW.date())
    tm = dict(fv.panel_lines(r, token="T"))["move"]
    assert re.search(r'data-mine-to="todo"[^>]* disabled title="' + mine.TEAM_OFF + '"', tm)
    # 작업 탭 행은 그대로
    from test_flow_view import _me
    import test_flow
    (w,) = test_flow._rows([_me(5, owner="")])
    assert [k for k, _h in fv.panel_lines(w, token="T")] == ["launch", "pin", "asker", "next", "recheck", "archive", "state", "edit", "log", "done"]
    assert fv.panel_primary(w, token="T")[0] == "info"


def test_mine_closed_panel_reopen():
    """「최근 끝남」의 직접 이슈 판 — 바닥 채운 단추가 「다시 열기」(`state=open`, `data-pl="state"` 라 flow.js 가 되돌리기 길로 낸다)."""
    r = _mine_row(8, "done", done_at="2026-10-13T10:00:00")
    key, pri = fv.panel_primary(r, token="T")
    assert key == "reopen"
    assert re.search(r'<form data-pl="state" action="/issues/8/state" method="post" data-wf-was="done" data-wf-pri>', pri)
    assert 'name="state" value="open"' in pri and fv.REOPEN in pri
    assert "move" not in [k for k, _h in fv.panel_lines(r, token="T")]        # 끝난 일은 옮기지 않는다


def test_mine_panel_renders_with_db_material(no_sessions):
    """판 조각(`render_panel`)도 「내가 할 일」 행이면 DB 에서 `mb` 를 싣는다 — 「옮기기」 줄과 「완료」 바닥."""
    conn = tracker.connect()
    try:
        iid = new_issue(conn, "견적 보내기", owner="me")
    finally:
        conn.close()
    code, h = fv.render_panel("T", iid, now=NOW)
    assert code == 200 and 'data-pl="move"' in h and f'data-mine-to="now" data-iid="{iid}"' in h
    foot = h[h.index("data-wf-foot"):]
    assert 'data-pl="done"' in foot and "data-wf-pri" in foot


def test_mine_rc_row_has_one_close_path():
    """챙길 날이 돌아온 직접 이슈 판 — 바닥 「완료」 하나가 닫는 길이고 「완료로」(`rcdone`) 줄은 없다. 「날짜 다시 잡기」는 남는다."""
    import mine_view
    import test_flow
    from test_flow_view import _rc_issue
    issue = _rc_issue(5)
    (r,) = test_flow._rows([issue])
    assert fv.tab_of(r) == "mine" and r["rc_only"]
    r["mb"] = mine_view.item_of(r, NOW.date(), rec=issue)
    keys = [k for k, _h in fv.panel_lines(r, token="T")]
    assert "rcdone" not in keys and "recheck" in keys and fv.panel_primary(r, token="T")[0] == "done"
    (w,) = test_flow._rows([_rc_issue(5, owner="")])          # 작업 탭의 챙길 차례 행은 그대로
    assert "rcdone" in [k for k, _h in fv.panel_lines(w, token="T")]


# ── 「내가 할 일」 매주 하는 일의 판(이슈 #20152 판 3 작업 6) ─────────────────────

def _jobs():
    """`batch.draft_jobs` 꼴 — 켜진 작업 둘(목 08:30·화 08:30), 꺼진 작업, 다른 이슈가 쥔 작업."""
    return [{"key": "repo.rk.weekly", "name": "주간보고 초안", "on": True, "scheds": [({3}, "08:30")], "when": "매주 목 08:30", "jid": 1},
            {"key": "repo.rk.tue", "name": "화요 초안", "on": True, "scheds": [({1}, "08:30")], "when": "매주 화 08:30", "jid": 2},
            {"key": "repo.rk.monthly", "name": "월간 정리", "on": False, "scheds": [], "when": "", "jid": 3},
            {"key": "repo.rk.other", "name": "분기 정리", "on": True, "scheds": [({4}, "09:00")], "when": "매주 금 09:00", "jid": 4}]


def _week_row(iid=6, st=None, *, jobs="default", job="", days="목", **kw):
    """매주 행 — 기한 내일(목), 오늘 2026-10-14(수). `row["week"]` 는 `_attach_week` 가 짓는 꼴."""
    import mine_view
    import test_flow
    from test_flow_view import _me
    issue = _me(iid, "open", title="주간 보고 올리기", due="2026-10-15", **kw)
    (r,) = test_flow._rows([issue])
    assert fv.tab_of(r) == "mine"
    r["week"] = {"days": days, "job": job, "job_name": "", "draft": (st or {}).get("k", ""), "st": st, "lead": 1, "was": "0123456789abcdef",
                 "next": "2026-10-22", "jobs": _jobs() if jobs == "default" else jobs, "taken": {"repo.rk.other": 9}, "home": ""}
    r["mb"] = mine_view_item(r, issue)
    return r


def mine_view_item(r, issue):
    import mine_view
    return mine_view.item_of(r, NOW.date(), rec=issue)


def test_week_panel_lines():
    """매주 행 판 — 묶음 4 가 `move` 다음 `wdays`·`wjob`·`wskip`, 묶음 5 는 `wstop`(「완료로」 대신), 바닥은 「이번 차례 끝 · 다음 10/22(목)」."""
    r = _week_row(6)
    keys = [k for k, _h in fv.panel_lines(r, token="T")]
    assert keys == ["info", "launch", "move", "wdays", "wjob", "wskip", "pin", "next", "recheck", "archive", "state", "edit", "log", "wstop"]
    assert "done" not in keys and "rcdone" not in keys
    assert {k: fv.LINE_GROUP[k] for k in ("wend", "wdays", "wjob", "wskip", "wstop")} == {"wend": 4, "wdays": 4, "wjob": 4, "wskip": 4, "wstop": 5}
    lines = dict(fv.panel_lines(r, token="T"))
    # 요일 줄 — 폼 하나에 요일 단추(월~금, 걸린 것만 눌림), JS 없이도 낸다
    days = lines["wdays"]
    assert re.match(r'<form data-pl="wdays" class="mb-mvl mw-days" role="group" aria-label="매주" action="/issues/6/week" method="post" data-mw>', days)
    assert 'name="do" value="day"' in days and 'name="was" value="0123456789abcdef"' in days and 'name="token" value="T"' in days
    assert re.findall(r'<button type="submit" name="day" value="(.)" aria-pressed="(true|false)"', days) == [
        ("월", "false"), ("화", "false"), ("수", "false"), ("목", "true"), ("금", "false")]
    assert "repeat" in days and " 매주</span>" in days
    skip = lines["wskip"]
    assert re.match(r'<form data-pl="wskip" action="/issues/6/week" method="post" data-mw>', skip) and 'name="do" value="skip"' in skip
    assert "이번은 건너뛰기" in skip and 'name="was" value="0123456789abcdef"' in skip
    stop = lines["wstop"]
    assert re.match(r'<form data-pl="wstop" action="/issues/6/state" method="post" data-wf-was="open">', stop)
    assert 'name="state" value="done"' in stop and "반복 그만두기 — 이슈를 닫는다" in stop and "stop_circle" in stop
    out = fv._lines_html(r, token="T", phone=False)
    assert '<hr class="wf-gap end"><form data-pl="wstop"' in out                  # 묶음 5 가 끝 간격 뒤
    key, pri = fv.panel_primary(r, token="T")
    assert key == "wend"
    assert re.search(r'<form data-pl="wend" action="/issues/6/week" method="post" data-mw data-wf-pri>', pri)
    assert 'name="do" value="end"' in pri and 'name="was" value="0123456789abcdef"' in pri and "이번 차례 끝 · 다음 10/22(목)" in pri
    # 토·일은 걸려 있을 때만 단추가 선다
    sat = dict(fv.panel_lines(_week_row(6, days="목토"), token="T"))["wdays"]
    assert re.findall(r'name="day" value="(.)" aria-pressed="(true|false)"', sat)[-1] == ("토", "true") and "일" not in re.findall(r'value="(.)"', sat)


def test_week_panel_ready_primary():
    """초안이 와 있으면 바닥이 「초안 열기」(그 리포트, 채운 단추 표식)이고 「이번 차례 끝」은 묶음 4 의 첫 줄(`move` 앞)로 선다."""
    r = _week_row(6, {"k": "ready", "rid": 5, "at": "08:41", "why": ""}, job="repo.rk.weekly")
    key, pri = fv.panel_primary(r, token="T")
    assert key == "wdraft"
    assert re.match(r'<a data-pl="wdraft" data-wf-pri href="/issues/6/report/5">', pri) and "초안 열기" in pri and "description" in pri
    lines = fv.panel_lines(r, token="T")
    keys = [k for k, _h in lines]
    assert keys[:3] == ["info", "launch", "wend"] and keys[3] == "move" and keys.index("wend") < keys.index("wdays")
    wend = dict(lines)["wend"]
    assert re.match(r'<form data-pl="wend" action="/issues/6/week" method="post" data-mw>', wend) and "이번 차례 끝" in wend
    assert "다음" not in wend and 'name="do" value="end"' in wend
    # 초안이 안 왔으면(만드는 중·못 옴) 바닥은 「이번 차례 끝 · 다음 …」이고 줄에는 `wend` 가 없다
    for k in ("make", "fail", "later"):
        r = _week_row(6, {"k": k, "rid": None, "at": "08:30", "why": ""}, job="repo.rk.weekly")
        assert fv.panel_primary(r, token="T")[0] == "wend" and "wend" not in [x for x, _h in fv.panel_lines(r, token="T")], k


def test_week_job_picker_options():
    """「초안」 줄 — 「없음 — 직접 쓴다」, 켜진 작업 「이름 · 매주 목 08:30」, 꺼진 작업 `disabled`, 다른 이슈가 쥔 작업 `disabled`, 고른 작업이 이 일의
    요일과 안 맞으면 어긋남 줄(폼 안 `small.mw-note`)."""
    r = _week_row(6, {"k": "later", "rid": None, "at": "08:30", "why": ""}, job="repo.rk.weekly")
    wjob = dict(fv.panel_lines(r, token="T"))["wjob"]
    assert re.match(r'<form data-pl="wjob" class="wf-ls2" aria-label="초안" action="/issues/6/week" method="post" data-mw>', wjob)
    assert 'name="do" value="job"' in wjob and 'name="was" value="0123456789abcdef"' in wjob and '<select name="job" aria-label="초안">' in wjob
    opts = re.findall(r'<option value="([^"]*)"([^>]*)>([^<]*)</option>', wjob)
    assert opts == [("", "", "없음 — 직접 쓴다"),
                    ("repo.rk.weekly", " selected", "주간보고 초안 · 매주 목 08:30"),
                    ("repo.rk.tue", "", "화요 초안 · 매주 화 08:30"),
                    ("repo.rk.monthly", " disabled", "월간 정리 · 꺼져 있다 — 배치에서 켠다"),
                    ("repo.rk.other", " disabled", "분기 정리 · 이미 #9 이 쓴다")]
    assert "mw-note" not in wjob and wjob.rstrip().endswith("바꾸기</button></form>")      # 맞으면 어긋남 줄이 없다
    # 안 쥐었으면 「없음」이 골라져 있다
    none = dict(fv.panel_lines(_week_row(6), token="T"))["wjob"]
    assert re.search(r'<option value="" selected>없음 — 직접 쓴다</option>', none) and 'value="repo.rk.weekly" selected' not in none
    # 화요 작업을 쥐면 목요일 일과 어긋난다
    off = dict(fv.panel_lines(_week_row(6, {"k": "later", "rid": None, "at": "08:30", "why": ""}, job="repo.rk.tue"), token="T"))["wjob"]
    assert ('<small class="mw-note">고른 작업은 매주 화 08:30 에 돈다 — 이 일의 요일(목)과 다르다</small></form>') in off
    # 이 이슈 자신이 쥔 작업은 「이미 쓴다」가 아니다
    mine_ = _week_row(6, {"k": "later", "rid": None, "at": "08:30", "why": ""}, job="repo.rk.other")
    mine_["week"]["taken"] = {"repo.rk.other": 6}
    assert '<option value="repo.rk.other" selected>분기 정리 · 매주 금 09:00</option>' in dict(fv.panel_lines(mine_, token="T"))["wjob"]


def test_week_lines_absent():
    """켜진 저장소가 없으면 `wjob` 이 없고, 반복 없는 행은 `wdays`(켜는 줄)만, 팀 행·닫힌 행에는 매주 줄이 없고, 작업 탭 행 판은 지금과 같다."""
    import mine
    w4 = ("wend", "wdays", "wjob", "wskip", "wstop")

    def week_keys(r):
        return [k for k, _h in fv.panel_lines(r, token="T") if k in w4]
    assert week_keys(_week_row(6, jobs=None)) == ["wdays", "wskip", "wstop"]                      # 켜진 저장소가 없다
    assert week_keys(_week_row(6, jobs=[])) == ["wdays", "wjob", "wskip", "wstop"]                 # 있는데 고를 작업이 없다 — 「없음」만
    plain = _mine_row(6)
    assert week_keys(plain) == ["wdays"] and "done" not in [k for k, _h in fv.panel_lines(plain, token="T")] and fv.panel_primary(plain, token="T")[0] == "done"
    assert re.findall(r'name="day" value="(.)" aria-pressed="(true|false)"', dict(fv.panel_lines(plain, token="T"))["wdays"]) == [
        (d, "false") for d in "월화수목금"]
    assert 'name="was" value="' + __import__("mineweek").was_of(None, "open", None) + '"' in dict(fv.panel_lines(plain, token="T"))["wdays"]
    team = _week_row(6)
    team["mb"] = dict(team["mb"], team=True)
    assert week_keys(team) == [] and fv.panel_primary(team, token="T")[0] == "done"
    shut = _mine_row(8, "done", done_at="2026-10-13T10:00:00")
    shut["week"] = _week_row(8)["week"]
    assert week_keys(shut) == [] and fv.panel_primary(shut, token="T")[0] == "reopen"
    # 작업 탭 행 판은 지금과 같다
    from test_flow_view import _me
    import test_flow
    (w,) = test_flow._rows([_me(5, owner="")])
    assert [k for k, _h in fv.panel_lines(w, token="T")] == ["launch", "pin", "asker", "next", "recheck", "archive", "state", "edit", "log", "done"]
    assert mine.TAB == "mine" and fv.panel_primary(w, token="T")[0] == "info"


def test_draft_session_keeps_mine_tab():
    """가드 시험(처음부터 통과가 정상 — 특성 고정) — 배치가 띄운 초안 세션은 이슈 세션(`issue_session`)을 안 만들어 이슈 행에 안 붙는다. 그 세션이
    살아 있어도 이 이슈 행은 「내가 할 일」 탭에 그대로 선다(판단 58)."""
    import test_flow
    from test_flow_view import _me
    s = test_flow._sess(None, "work", "work", job="repo.rk.weekly", job_at="2026-10-14T08:30:00")
    rows = test_flow._rows([_me(6, "open", title="주간 보고 올리기", due="2026-10-15")], [s])
    by = {r["iid"]: r for r in rows}
    assert fv.tab_of(by[6]) == "mine" and not (by[6].get("session") or {}).get("live")


def test_week_rc_row_closes_only_through_wstop():
    """챙길 날이 돌아온 매주 행 — 닫는 길은 `wstop` 하나다(`rcdone`·`done` 없음, 선행 점검 F12). 「날짜 다시 잡기」는 남는다."""
    import mine_view
    import test_flow
    from test_flow_view import _rc_issue
    issue = _rc_issue(5)
    (r,) = test_flow._rows([issue])
    assert fv.tab_of(r) == "mine" and r["rc_only"]
    r["week"] = _week_row(5)["week"]
    r["mb"] = mine_view.item_of(r, NOW.date(), rec=issue)
    keys = [k for k, _h in fv.panel_lines(r, token="T")]
    assert "rcdone" not in keys and "done" not in keys and "recheck" in keys and keys[-1] == "wstop" and fv.panel_primary(r, token="T")[0] == "wend"
