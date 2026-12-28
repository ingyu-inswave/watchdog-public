"""이슈 출처 가르기 판 C(이슈 #20259 설계 4.4) — 차례별 목록의 세션이 연 행과 그 재료. 접힌 구획은 걷었다(이슈 #20413)."""
import tracker
from helpers import new_issue


def _set(conn, iid, asker):
    conn.execute("UPDATE issue SET asker=? WHERE id=?", (asker, iid))
    conn.commit()


def _collapsed(conn, iid):
    rows = tracker.collapse_chains(conn, [tracker.get(conn, iid)])
    assert len(rows) == 1
    return rows[0]


def test_chain_is_auto_only_when_every_member_is_auto(conn):
    root = new_issue(conn, "세션이 연 처음")
    child = new_issue(conn, "세션 후속", parent_id=root)
    tracker.update(conn, root, state="done")
    _set(conn, root, "auto")
    _set(conn, child, "auto")
    assert _collapsed(conn, child)["_auto"] is True
    _set(conn, root, "me")                      # 하나라도 사람 쪽이면 그 행은 사람 쪽 — 사람이 바란 일이 접히지 않는다
    assert _collapsed(conn, child)["_auto"] is False


def test_lone_issue_follows_its_own_value_and_blank_is_me(conn):
    a = new_issue(conn, "혼자")
    _set(conn, a, "auto")
    assert _collapsed(conn, a)["_auto"] is True
    _set(conn, a, "")                           # 채우기 전·받기로 들어온 빈 값은 사람 쪽(`is_auto`)
    assert _collapsed(conn, a)["_auto"] is False


# ── 차례별 목록의 세션이 연 행(설계 4.5 → 이슈 #20413 — 제 구획에 서고 표기로 가린다) ─────────────────────────────────────────────────

import re  # noqa: E402

import flow_view as fv  # noqa: E402
import issuegroup  # noqa: E402
import test_flow  # noqa: E402
from test_flow_view import NOW  # noqa: E402


def _iss(iid, state="open", *, auto=False, frm=None, pinned=0):
    return {"id": iid, "title": f"이슈 {iid}", "state": state, "tags": "", "done_at": None, "_rep_state": state,
            "asker": "auto" if auto else "me", "from_id": frm, "pinned": pinned}


def _mixed():
    """대기(세션이 연 #1 · 내 #2), 진행 중(세션이 연 #3), 내 차례(세션이 연 #4 — 결정을 묻는다), 고정(세션이 연 #5)."""
    issues = [_iss(1, auto=True, frm=50), _iss(2), _iss(3, "doing", auto=True), _iss(4, "doing", auto=True, frm=60),
              _iss(5, auto=True, pinned=1)]
    sess = [test_flow._sess(3, "work", "working", bg="cccccccc11112222"), test_flow._sess(4, "wait", "ask", bg="dddddddd11112222")]
    return test_flow._rows(issues, sess)


def _sec(h, key):
    m = re.search(rf'<section class="wf-gp[^"]*" id="wf-g-{key}".*?</section>', h, re.S)
    return m.group(0) if m else ""


def _keys(html):
    return re.findall(r'data-key="(issue-\d+)"', html)


def test_session_opened_rows_stand_in_their_own_group_and_only_the_sheet_says_so():
    """세션이 연 이슈도 제 묶음에 사람이 연 것과 똑같이 선다(이슈 #20413). 「세션이 연 이슈」는 작업 탭의 행에 없고 시트와 판이 말한다(이슈 #20762)."""
    rows = _mixed()
    by = {r["iid"]: r for r in rows}
    assert by[4]["bucket"] == "me" and by[3]["bucket"] == "run" and by[1]["bucket"] == "wait"
    h = fv.render_list(rows, token="T", now=NOW)
    assert 'id="wf-g-auto"' not in h and "data-auto" not in h and "wf-from" not in h
    assert {k: _keys(_sec(h, k)) for k in ("me", "run", "fresh")} == {"me": ["issue-4"], "run": ["issue-3"], "fresh": ["issue-5", "issue-1", "issue-2"]}
    assert [re.search(r"data-gn>(\d+)<", _sec(h, k)).group(1) for k in ("me", "run", "fresh")] == ["1", "1", "3"]
    line, info = {}, {}
    for r in rows:
        one = h.split(f'data-key="issue-{r["iid"]}"')[1].split('<div class="wf-row"')[0]
        line[r["iid"]], info[r["iid"]] = one.split("</a>")[0], one.split('class="rp-info"')[1] if 'class="rp-info"' in one else ""
    assert not any("wf-au" in x or fv.AUTO_NAME in x for x in line.values())
    for iid, frm in ((1, 50), (3, None), (4, 60), (5, None)):
        said = re.sub(r"<[^>]+>", "", info[iid])
        assert fv.AUTO_NAME in said and (frm is None or f"#{frm} 에서" in said), iid
    assert fv.AUTO_NAME not in info[2]


def test_dim_title_rule_in_shell_css():
    """세션이 연 행은 제목이 흐리다(결정 20413.3) — 규칙은 `au` 행의 `.wf-t` 에 건다."""
    import pathlib
    css = (pathlib.Path(fv.__file__).parent / "web" / "shell.css").read_text(encoding="utf-8")
    assert re.search(r'\.wf-row\.au \.wf-t\s*\{[^}]*color:\s*var\(--muted\)', css)
    assert ".wf-au" in css and ".wf-auto" not in css


def test_no_fold_while_filtering_either():
    rows = _mixed()
    h = fv.render_list(rows, token="T", now=NOW, q="이슈")
    assert "data-auto" not in h and 'id="wf-g-auto"' not in h
    assert _keys(_sec(h, "run")) == ["issue-3"] and _keys(_sec(h, "fresh")) == ["issue-5", "issue-1", "issue-2"]


def test_the_done_tab_marks_a_session_opened_row_right_after_its_number():
    """끝남 탭의 행은 번호 바로 뒤에 표지를 단다 — 폰·데스크톱 같은 마크업이고 툴팁·읽기 이름은 「세션이 연 이슈 · #N 에서」, 글로 풀지 않는다(결정 20413.1)."""
    done = [dict(_iss(i, "done", auto=i == 1, frm=50 if i == 1 else None), done_at="2026-10-14T09:00:00") for i in (1, 2)]
    h = fv.render_list(test_flow._rows(done), token="T", now=NOW, tab="done")
    assert sorted(_keys(h)) == ["issue-1", "issue-2"]
    div = {i: h.split(f'data-key="issue-{i}"')[0].rsplit("<div ", 1)[1].split('"')[1].split() for i in (1, 2)}
    assert "au" in div[1] and "au" not in div[2]
    r1, r2 = (h.split(f'data-key="issue-{i}"')[1].split("</a>")[0] for i in (1, 2))
    t = re.search(r'<span class="wf-t" data-lp-t data-wd-name><span class="id">#1</span> (<span class="wf-au".*?</span></span>)', r1, re.S)
    assert t, r1[:300]
    m = re.fullmatch(r'<span class="wf-au" title="([^"]*)" role="img" aria-label="([^"]*)"><span class="msr[^"]*"[^>]*>(\w+)</span></span>', t.group(1))
    assert m, t.group(1)
    assert m.group(3) == fv.AUTO_ICON == "auto_awesome"
    assert m.group(1) == m.group(2) and m.group(1).startswith(f"{fv.AUTO_NAME} · #50 에서")
    assert "세션이 연" not in re.sub(r'title="[^"]*"|aria-label="[^"]*"', "", r1)
    assert "wf-au" not in r2


def test_only_session_opened_rows_left_show_as_usual():
    rows = test_flow._rows([_iss(1, auto=True, frm=50)])
    h = fv.render_list(rows, token="T", now=NOW)
    assert _keys(_sec(h, "fresh")) == ["issue-1"] and fv.EMPTY not in h and fv.EMPTY_OPEN not in h


def test_session_opened_rows_share_the_fold_of_the_group():
    """세션이 연 이슈도 「시작 전」의 접이를 함께 쓴다 — 따로 스무 건씩 세우던 것이 목록을 두 배로 늘렸다(이슈 #20413)."""
    rows = test_flow._rows([_iss(i, auto=i % 2 == 0) for i in range(1, 9)])
    sec = _sec(fv.render_list(rows, token="T", now=NOW), "fresh")
    desk, _phone = issuegroup.SHOW["fresh"]
    assert _keys(sec[:sec.index("data-sfbox")]) == [f"issue-{i}" for i in range(1, desk + 1)]
    assert _keys(sec[sec.index("data-sfbox"):]) == [f"issue-{i}" for i in range(desk + 1, 9)] and f"{8 - desk}건 더" in sec


def test_panel_line_toggles_the_mark():
    rows = {r["iid"]: r for r in _mixed()}
    lines = dict(fv.panel_lines(rows[1], token="T"))
    keys = [k for k, _h in fv.panel_lines(rows[1], token="T")]
    assert keys[keys.index("pin") + 1] == "asker"                       # 「고정」 바로 뒤(판단 9)
    a = lines["asker"]
    assert 'action="/issues/1/asker"' in a and 'name="to" value="me"' in a and 'name="chain" value="1"' in a
    assert fv.TO_ME in a and "목록 제목 앞 표지를 뗀다" in a and 'name="back" value="flow"' in a and "shortcut" in a
    b = dict(fv.panel_lines(rows[2], token="T"))["asker"]
    assert 'name="to" value="auto"' in b and fv.TO_AUTO in b and "목록 제목 앞에 표지를 붙인다" in b


def test_asker_chain_moves_every_member_and_undo_restores_only_the_moved(conn, monkeypatch):
    import json

    import disposition
    import issues
    root = new_issue(conn, "세션이 연 처음")
    child = new_issue(conn, "후속", parent_id=root)
    _set(conn, root, "auto")
    _set(conn, child, "me")
    monkeypatch.setattr(disposition, "by_hand", lambda: True)
    code, body, _loc = issues.handle_asker(child, {"to": ["auto"], "chain": ["1"], "fmt": ["json"]})
    j = json.loads(body)
    assert code == 200 and j["ok"] and j["undo"] == {"to": "me", "ids": str(child)}
    assert j["said"] == "— 세션이 연 이슈로 옮겼다"                       # 조사는 낱말마다(「내 목록로」 아님, 판 C 사본 실측)
    assert all(tracker.is_auto(tracker.get(conn, x)) for x in (root, child))
    code, body, _loc = issues.handle_asker(child, {"to": ["me"], "ids": [str(child)], "fmt": ["json"]})
    assert code == 200 and json.loads(body)["said"] == "— 내 목록으로 옮겼다"
    assert tracker.is_auto(tracker.get(conn, root)) and not tracker.is_auto(tracker.get(conn, child))   # 섞인 처음 값으로
    code, _b, _l = issues.handle_asker(root, {"to": ["me"], "chain": ["1"]})
    assert code == 200 and not tracker.is_auto(tracker.get(conn, root))
    monkeypatch.setattr(disposition, "by_hand", lambda: False)
    _set(conn, root, "auto")
    code, body, _loc = issues.handle_asker(root, {"to": ["me"], "chain": ["1"], "fmt": ["json"]})
    assert code == 403 and json.loads(body)["ok"] is False and tracker.is_auto(tracker.get(conn, root))
    code, _b, _l = issues.handle_asker(root, {"to": ["me"], "chain": ["1"]})
    assert code == 403 and tracker.is_auto(tracker.get(conn, root))


def test_src_frag_marks_only_session_opened_issues(conn):
    import issues
    a = new_issue(conn, "세션이 연")
    b = new_issue(conn, "내 것")
    _set(conn, a, "auto")
    conn.execute("UPDATE issue SET from_id=? WHERE id=?", (b, a))
    conn.commit()
    got = issues._src_frag(tracker.get(conn, a))
    assert f' · 세션이 연 이슈 · <a href="/issues/{b}">#{b}</a> 에서' in got
    assert "세션이 연 이슈" not in issues._src_frag(tracker.get(conn, b))
    line = issues._asker_line("T", tracker.get(conn, a), "")
    assert 'name="to" value="me"' in line and 'name="chain" value="1"' in line and fv.TO_ME in line
    assert fv.TO_AUTO in issues._asker_line("T", tracker.get(conn, b), "")


def test_detail_asker_line_stays_for_personal_issue_on_a_joined_console(conn):
    """팀에 합류한 관제소의 개인 이슈는 「개인」 표지가 서도 ⋯ 판 옮기기 줄이 선다 — 팀 번호 이슈만 뺀다(판 C 사본 실측)."""
    import issues
    a = new_issue(conn, "세션이 연")
    _set(conn, a, "auto")
    row = tracker.get(conn, a)
    assert fv.TO_ME in issues._asker_slot("T", row, "", {"mark": "개인", "kind": "idle", "people": None})
    assert fv.TO_ME in issues._asker_slot("T", row, "", None)
    assert issues._asker_slot("T", row, "", {"mark": "팀 · 담당 없음", "kind": "warn", "people": ["kim"]}) == ""


def test_panel_line_skips_team_number_rows():
    """팀 번호 이슈 행은 판·시트에도 옮기기 줄이 없다 — 상세(`issues._asker_slot`)와 같은 잣대(판 C 리뷰 Minor 1)."""
    row = dict({r["iid"]: r for r in _mixed()}[1], team=True)
    assert "asker" not in dict(fv.panel_lines(row, token="T"))


def test_detail_asker_line_follows_the_whole_chain(conn):
    """섞인 행(닫힌 세션이 연 부모 + 사람 후속)은 사람 쪽이니 상세 줄도 「세션이 연 이슈로」다(판 C 리뷰 Minor 2)."""
    import chain_state
    import issues
    root = new_issue(conn, "세션이 연 처음")
    child = new_issue(conn, "사람 후속", parent_id=root)
    tracker.update(conn, root, state="done")
    _set(conn, root, "auto")
    chain = chain_state.members(conn, root)
    assert fv.TO_AUTO in issues._asker_line("T", tracker.get(conn, root), "", chain=chain)
    assert issues._src_frag(tracker.get(conn, root)).count("세션이 연 이슈") == 1    # 출처 조각은 이 이슈 하나의 사실
    _set(conn, child, "auto")
    assert fv.TO_ME in issues._asker_line("T", tracker.get(conn, root), "", chain=chain_state.members(conn, root))
