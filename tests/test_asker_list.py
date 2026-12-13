"""이슈 출처 가르기 판 C(이슈 #20259 설계 4.4) — 차례별 목록의 접힌 구획 「세션이 연 이슈」와 그 재료."""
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
    _set(conn, root, "auto")
    _set(conn, child, "auto")
    assert _collapsed(conn, child)["_auto"] is True
    _set(conn, root, "me")                      # 하나라도 사람 쪽이면 사슬은 사람 쪽 — 사람이 바란 일이 접히지 않는다
    assert _collapsed(conn, child)["_auto"] is False


def test_lone_issue_follows_its_own_value_and_blank_is_me(conn):
    a = new_issue(conn, "혼자")
    _set(conn, a, "auto")
    assert _collapsed(conn, a)["_auto"] is True
    _set(conn, a, "")                           # 채우기 전·받기로 들어온 빈 값은 사람 쪽(`is_auto`)
    assert _collapsed(conn, a)["_auto"] is False


# ── 차례별 목록의 접힌 구획(설계 4.4·4.5, 판 C decisions.md) ─────────────────────────────────────────────────

import re  # noqa: E402

import flow_view as fv  # noqa: E402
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
    m = re.search(rf'<section class="wf-b[^"]*" id="wf-g-{key}".*?</section>', h, re.S)
    return m.group(0) if m else ""


def _keys(html):
    return re.findall(r'data-key="(issue-\d+)"', html)


def test_unfiltered_list_folds_session_opened_rows_at_the_bottom_and_counts_them_apart():
    rows = _mixed()
    by = {r["iid"]: r for r in rows}
    assert by[4]["bucket"] == "me" and by[3]["bucket"] == "run" and by[1]["bucket"] == "wait"
    h = fv.render_list(rows, token="T", now=NOW)
    auto = _sec(h, "auto")
    assert h.rindex('id="wf-g-auto"') > max(h.index(f'id="wf-g-{b}"') for b in ("pin", "me", "wait"))   # 맨 아래
    assert _keys(auto) == ["issue-3", "issue-1"]                       # 원래 구획 차례(진행 중 → 대기)
    assert "<details class=\"wf-bl\" data-auto>" in auto and "<details class=\"wf-bl\" data-auto open" not in auto   # 기본 접힘
    n = fv.bucket_counts(rows)
    assert n["auto"] == 2 and n["run"] == 0 and n["wait"] == 1 and n["me"] == 1 and n["pin"] == 1
    assert f'<h2>{fv.AUTO_NAME} <span class="pill idle">2</span></h2>' in auto
    assert "진행 중 1 · 대기 1" in auto                                  # 데스크톱 갈래 덧글
    # 층 머리(원래 구획 이름)와 꼬리 끝 「#N 에서」 — 행마다 구획 낱말을 달지 않는다(판단 4·5)
    assert re.findall(r'<div class="wf-al"[^>]*>.*?<b>([^<]+)</b>', auto) == ["진행 중", "대기"]
    row1 = auto.split('data-key="issue-1"')[1]
    assert '<span class="wf-from">#50 에서</span>' in row1.split("</a>")[0]
    assert "wf-aw" not in auto                                           # 접힌 구획 안에는 「세션이 연」 낱말이 없다
    # 고정과 내 차례는 갈래를 안 본다 — 세션이 연 행이 그 자리에 서고 꼬리 끝에 「세션이 연」(판단 8, 설계 4.5)
    assert _keys(_sec(h, "me")) == ["issue-4"] and _keys(_sec(h, "run")) == ["issue-5"]     # 고정은 진행 구획 안 묶음(이슈 #20361)
    assert f'<span class="wf-aw">{fv.AUTO_WORD}</span>' in _sec(h, "me")
    # 위에 선 행의 「세션이 연」은 꼬리 맨 앞이고 꼬리 툴팁 머리에도 있다 — 끝에 두면 말줄임에 잘렸다(판 C 독립 확인 3·4번)
    tail = re.search(r'<span class="wf-st[^"]*" data-lp-m title="([^"]*)">(.*?)</span>(?=<span class="wf-cost|</a>)', _sec(h, "me"), re.S)
    body = re.sub(r'^<span class="wf-mk2">.*?</span></span>', "", tail.group(2))   # 좁은 꼴 표지 둘째 자리 뒤(이슈 #20284)
    # 맨 앞 값 칸이 「세션이 연」이다 — 꼬리 값 칸(`.wf-v`, 값 열쇠 auto)으로 감싼다(이슈 #20361 fa11a901)
    assert re.match(rf'<span class="wf-v[^"]*" data-v="auto"><span class="wf-aw">{fv.AUTO_WORD}</span>', body) and tail.group(1).startswith(fv.AUTO_WORD)
    assert re.search(r'title="#50 에서', auto)                         # 접힌 구획 안 「#N 에서」도 툴팁 머리에
    assert _keys(_sec(h, "wait")) == ["issue-2"] and "wf-pins" in _sec(h, "run") and _keys(_sec(h, "run")) == ["issue-5"]
    assert fv.subtitle(rows).endswith(f"· {fv.AUTO_NAME} 2")


def test_my_turn_rows_never_fold():
    """결정을 묻는 세션이 연 이슈는 내 차례에 선다(설계 4.5) — 구획이 `me` 인 행은 어느 셈에서도 접힌 구획에 안 든다."""
    rows = _mixed()
    me = [r for r in rows if r["bucket"] == "me"]
    assert me and all(r["auto"] for r in me)
    assert not any(fv.folds_auto(r) for r in me) and all(fv.count_slot(r) == "me" for r in me)
    assert not set(map(id, me)) & set(map(id, fv._auto_rows(rows)))


def test_filtering_folds_nothing_and_marks_session_opened_rows_in_their_own_section():
    rows = _mixed()
    h = fv.render_list(rows, token="T", now=NOW, q="이슈")
    assert "data-auto" not in h and 'id="wf-g-auto"' not in h
    run, wait = _sec(h, "run"), _sec(h, "wait")
    assert _keys(run) == ["issue-5", "issue-3"] and _keys(wait) == ["issue-1", "issue-2"]
    assert f'<span class="wf-aw">{fv.AUTO_WORD}</span>' in run
    assert "wf-from" not in h
    n = fv.bucket_counts(rows, filtering=True)
    assert n["auto"] == 0 and n["run"] == 1 and n["wait"] == 2
    # 거를 때 보이는 센 행의 합 == 거르지 않을 때 구획 수의 합(접힌 구획 포함) — 치는 순간 셈과 서버 셈이 갈리지 않는다
    assert sum(n.values()) == sum(fv.bucket_counts(rows).values())


def test_only_session_opened_rows_left_shows_the_empty_note_and_the_fold():
    rows = test_flow._rows([_iss(1, auto=True, frm=50)])
    h = fv.render_list(rows, token="T", now=NOW)
    assert fv.AUTO_EMPTY.format(n=1) in h and 'id="wf-g-auto"' in h and fv.EMPTY not in h
    assert 'id="wf-g-auto"' not in fv.render_list(test_flow._rows([_iss(2)]), token="T", now=NOW)   # 0건이면 안 그린다


def test_wait_layer_hides_rows_after_the_cap_behind_a_more_button():
    import issues
    cap = issues.WAIT_FOLD_AFTER
    rows = test_flow._rows([_iss(i, auto=True) for i in range(1, cap + 4)])
    auto = _sec(fv.render_list(rows, token="T", now=NOW), "auto")
    assert auto.count(" hidden data-wover") == 3
    assert '<button type="button" class="wf-amore" data-amore data-wmore>대기 3건 더 보기</button>' in auto
    assert 'data-wmore href' not in auto                                 # 만든 순 「대기 모두」 줄은 내 대기 몫이다


def test_panel_line_moves_the_row_the_other_way():
    rows = {r["iid"]: r for r in _mixed()}
    lines = dict(fv.panel_lines(rows[1], token="T"))
    keys = [k for k, _h in fv.panel_lines(rows[1], token="T")]
    assert keys[keys.index("pin") + 1] == "asker"                       # 「고정」 바로 뒤(판단 9)
    a = lines["asker"]
    assert 'action="/issues/1/asker"' in a and 'name="to" value="me"' in a and 'name="chain" value="1"' in a
    assert fv.TO_ME in a and "대기 구획에 선다" in a and 'name="back" value="flow"' in a and "shortcut" in a
    b = dict(fv.panel_lines(rows[2], token="T"))["asker"]
    assert 'name="to" value="auto"' in b and fv.TO_AUTO in b and "아래 접힌 구획" in b
    assert "내 차례에 그대로 선다" in dict(fv.panel_lines(rows[4], token="T"))["asker"]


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
    """섞인 사슬(세션이 연 부모 + 사람 후속)은 목록에서 위에 서니 상세 줄도 「세션이 연 이슈로」다(판 C 리뷰 Minor 2)."""
    import chain_state
    import issues
    root = new_issue(conn, "세션이 연 처음")
    child = new_issue(conn, "사람 후속", parent_id=root)
    _set(conn, root, "auto")
    chain = chain_state.members(conn, root)
    assert fv.TO_AUTO in issues._asker_line("T", tracker.get(conn, root), "", chain=chain)
    assert issues._src_frag(tracker.get(conn, root)).count("세션이 연 이슈") == 1    # 출처 조각은 이 이슈 하나의 사실
    _set(conn, child, "auto")
    assert fv.TO_ME in issues._asker_line("T", tracker.get(conn, root), "", chain=chain_state.members(conn, root))
