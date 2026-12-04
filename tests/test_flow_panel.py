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

def test_panel_structure(no_sessions):
    iid = _seed_panel_issue()
    code, h = fv.render_panel("TOK", iid, now=NOW)
    assert code == 200
    assert h.startswith(f'<div class="wf-panel" data-panel="{iid}">') and h.endswith("</div>")
    # 머리 — 번호, 전체 화면, 제목(이스케이프)
    assert f'href="/issues/{iid}">' in h and "전체 화면" in h
    assert "패널 견본 &lt;b&gt;굵게&lt;/b&gt;" in h and "<b>굵게</b>" not in h
    # 칩 줄은 상세의 설정 블록으로
    chips = re.findall(r'<a class="ichip" href="([^"]+)"', h)
    assert chips and set(chips) == {f"/issues/{iid}#iset"}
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


def test_panel_decision_card_answers_back_to_flow_with_row_key(no_sessions):
    iid = _seed_panel_issue()
    _code, h = fv.render_panel("TOK", iid, now=NOW)
    assert 'id="idec"' not in h                              # 패널의 결정 카드는 상세 앵커를 안 단다
    rows = re.findall(r'<div class="row drow" id="d\d+" tabindex="-1"([^>]*)>', h)
    assert rows and all(r.startswith(f' data-key="issue-{iid}"') for r in rows)
    forms = re.findall(r'<form[^>]*action="/decisions/\d+/answer"[^>]*>(.*?)</form>', h, re.S)
    assert len(forms) >= 3                                   # 선택지 둘 + 직접
    for f in forms:
        assert ui.hidden("back", flow.BACK) in f and ui.hidden("token", "TOK") in f
    assert 'name="opt" value="1"' in h and 'name="opt" value="2"' in h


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
    assert f'data-key="issue-{child}"' in h and "뿌리의 물음" in h


def test_panel_missing_issue_is_404_with_same_root(no_sessions):
    code, h = fv.render_panel("TOK", 987654, now=NOW)
    assert code == 404 and h.startswith('<div class="wf-panel" data-panel="987654">')
    assert 'class="alert"' in h and 'href="/issues/987654"' in h


def test_panel_failure_is_alert_not_exception(monkeypatch):
    def boom(conn, iid, now=None):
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


# ── 목록 조각(태스크 8) ─────────────────────────────────────────────────────

def test_list_fragment_root_is_the_list_with_counts(monkeypatch):
    rows = flow.rows([{"id": 1, "title": "t", "state": "open", "tags": "", "done_at": None}], [], [], {},
                     today="2026-10-14", now=NOW)
    monkeypatch.setattr(flow, "build", lambda conn, now=None: (rows, [("알림 제목", "사유", "")], "<p>낡음</p>"))
    h = fv.render_list_fragment("TOK")
    assert h.startswith('<div class="wf-list lite" data-pane="list" aria-label="작업 목록" '
                        'data-sub="내 차례 0 · 진행 중 0 · 최근 끝남 0 · 대기 1">')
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
