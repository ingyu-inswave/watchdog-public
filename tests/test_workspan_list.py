"""#20134 판 C Task 11 — 이슈 목록(차례별)의 일 층: 꼬리 글 맨 앞 조각, 「일 아직」 행 자리, 최근 끝남 일 끝 차례.

규칙 전문은 시안 `specs/2026-12-10-work-span-mockups/decisions.md` 판단 22~25·33·34·41·45·51~59 와 2.3 절(목록 한 줄 경우 다섯)이다.
행은 `flow.build`(차례별 보기 그대로 — `collect(done_facts=True, stages=True)` → `rows`)로 짓고 그림은 `flow_view.render_list` 로 잰다.
시각은 지금에서 거꾸로 잰 상대값만 쓴다(픽스처 절대 날짜 금지)."""
import datetime

import pytest

import flow
import flow_view as fv
import tracker
import workspan


def _ts(hours=0):
    return (datetime.datetime.now() - datetime.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def _issue(conn, title, *, age=300, parent=None, came_from=None):
    iid = tracker.create(conn, title, size="S", parent_id=parent)
    conn.execute("UPDATE issue SET created=?, updated=?, from_id=? WHERE id=?", (_ts(age), _ts(age), came_from, iid))
    conn.commit()
    return iid


def _launch(conn, iid, age):
    tracker.add_session(conn, iid, "t", bg_id=f"s{iid:07d}-{age}")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (_ts(age), iid))
    conn.commit()


def _close(conn, iid, age):
    stamp = _ts(age)
    conn.execute("UPDATE issue SET state='done', done_at=?, updated=? WHERE id=?", (stamp, stamp, iid))
    conn.commit()
    return stamp


@pytest.fixture
def cold(monkeypatch):
    """세션 목록 캐시는 빈 채(산 세션 없음) — 행 묶음은 DB 만으로 정해진다."""
    import sessionlist as sl
    monkeypatch.setattr(sl, "_assembled", lambda more, now, wait=True: (([], [], 0), ""))


@pytest.fixture
def capped(monkeypatch):
    """목록 상한·최근 끝남 20건 밖을 흉내 낸다 — 닫힌 이슈는 `list_issues`·`recent_done` 이 안 준다."""
    real = tracker.list_issues
    monkeypatch.setattr(tracker, "list_issues", lambda conn, **kw: [r for r in real(conn, **kw) if r["state"] != "done"])
    monkeypatch.setattr(tracker, "recent_done", lambda conn, limit: [])


@pytest.fixture
def five(conn):
    """2.3 절 경우 다섯. 열린 이슈는 세션이 없어 모두 대기에 선다."""
    c = {}
    # 경우 1 — 처음 이슈 열림 · 다른 막는 것 있음(a1 → b1 띄움)
    c["a1"] = _issue(conn, "경우1 처음", age=200)
    c["b1"] = _issue(conn, "경우1 이어 생김", age=190, came_from=c["a1"])
    _launch(conn, c["a1"], 199)
    _launch(conn, c["b1"], 180)
    # 경우 1 — 막는 것이 이 이슈뿐 · 남겨 둔 것 있음(a1b → l1b 안 띄움)
    c["a1b"] = _issue(conn, "경우1b 처음", age=170)
    c["l1b"] = _issue(conn, "경우1b 남겨 둠", age=160, came_from=c["a1b"])
    _launch(conn, c["a1b"], 169)
    # 경우 2 — 처음 이슈 닫힘 · 일 아직(오래전에 닫혔고, 막는 것 b2 는 이어 생긴 것이라 다른 사슬이다)
    c["a2"] = _issue(conn, "경우2 처음", age=900)
    c["b2"] = _issue(conn, "경우2 이어 생김", age=880, came_from=c["a2"])
    _launch(conn, c["a2"], 899)
    _launch(conn, c["b2"], 870)
    _close(conn, c["a2"], 850)
    # 경우 3 — 일 끝남(a3 50시간 전 닫힘, 이어 생긴 b3 이 5시간 전 닫혀 일이 끝났다). z 는 그 사이에 닫힌 혼자인 이슈
    c["a3"] = _issue(conn, "경우3 처음", age=100)
    c["b3"] = _issue(conn, "경우3 이어 생김", age=90, came_from=c["a3"])
    _launch(conn, c["a3"], 99)
    _launch(conn, c["b3"], 80)
    _close(conn, c["a3"], 50)
    _close(conn, c["b3"], 5)
    c["z"] = _issue(conn, "혼자 닫힌 이슈", age=60)
    _close(conn, c["z"], 30)
    # 경우 5 — 일 끝남 + 남겨 둔 것만(b5 띄움·닫힘, l5 안 띄움 — a5 의 [인계] 로그가 l5 를 가리킨다)
    c["a5"] = _issue(conn, "경우5 처음", age=70)
    c["b5"] = _issue(conn, "경우5 이어 생김", age=65, came_from=c["a5"])
    c["l5"] = _issue(conn, "경우5 남겨 둠", age=64, came_from=c["a5"])
    _launch(conn, c["a5"], 69)
    _launch(conn, c["b5"], 60)
    _close(conn, c["a5"], 40)
    _close(conn, c["b5"], 8)
    tracker.add_log(conn, c["a5"], f"[인계] 후속 #{c['l5']}")
    return c


def _build(conn):
    rows, _n, _s = flow.build(conn, now=datetime.datetime.now())
    return rows


def _frag(row):
    """행이 실은 일(`row["work"]`)의 목록 조각 글(`workspan.list_frag`) — 행이 색인·`work_of` 와 같은 일을 싣는지 이 글로 잰다. 화면의
    조각은 값 span(`row_tail`)·값 표(`value_table`)로 바뀌어 `flow_view.work_frag` 는 걷었다(이슈 #20284 S4)."""
    w = row.get("work")
    return workspan.list_frag(w, row["iid"]) if w and row.get("iid") is not None else ""


def _row(rows, iid):
    got = [r for r in rows if r["iid"] == iid]
    assert len(got) == 1, [(r["iid"], r["bucket"], r.get("exc")) for r in got]
    return got[0]


def test_five_cases_carry_the_task9_fragment(conn, cold, five):
    """경우 1·3·4·5 조각은 `workspan.list_frag` 값 그대로다(판단 27 — 글은 한 곳). 경우 2 는 아래 시험이 따로 잰다."""
    c, rows = five, _build(conn)
    idx = workspan.index(conn)
    want = {
        c["a1"]: "일 아직 · 막는 것 이 이슈 외 1건",
        c["b1"]: f"처음 #{c['a1']}",
        c["a1b"]: "남겨 둠 1건",
        c["l1b"]: f"처음 #{c['a1b']} · 남겨 둠",
        c["l5"]: f"처음 #{c['a5']} · 남겨 둠",
        c["b3"]: f"처음 #{c['a3']}",
    }
    for iid, text in want.items():
        r = _row(rows, iid)
        assert _frag(r) == workspan.list_frag(idx[iid], iid) == text, iid
    a3 = _row(rows, c["a3"])
    assert _frag(a3) == workspan.list_frag(idx[c["a3"]], c["a3"]) and _frag(a3).startswith("일 끝남 ")
    a5 = _row(rows, c["a5"])
    assert _frag(a5) == workspan.list_frag(idx[c["a5"]], c["a5"])
    assert _frag(a5).startswith("일 끝남 ") and _frag(a5).endswith(" · 남겨 둠 1건")
    assert _frag(_row(rows, c["z"])) == ""                          # 이슈 하나뿐인 일(판단 21) — 조각 없음
    # 행 꼬리는 「처음 이슈 #N」 값이다(이슈 #20284 S1 — 까닭·덧말 뒤 차례)
    html = fv.row_html(_row(rows, c["b1"]))
    st = html[html.index('class="wf-st"'):html.index("</a>")]
    assert f'<span class="wf-v xm" data-v="first">처음 이슈 #{c["a1"]}</span>' in st and "wf-wk" not in st


def test_closed_first_stands_right_above_its_blocker_not_in_recent_done(conn, cold, capped, five):
    """경우 2(판단 41·45) — 목록 상한·최근 끝남 밖이어도 실리고, 막는 것 줄 바로 위에 선다. 최근 끝남·후속 확인 층에 없다."""
    c, rows = five, _build(conn)
    a2, b2 = _row(rows, c["a2"]), _row(rows, c["b2"])
    assert a2["work_wait"] and a2["bucket"] == b2["bucket"] == "wait"
    assert rows.index(a2) + 1 == rows.index(b2)
    assert a2["verdict"] == "" and a2["layer"] == ""
    assert not [r for r in rows if r["iid"] == c["a2"] and r["bucket"] == "done"]
    assert a2["lead"] == "block" and a2["why"] == "" and a2["note"] == []
    idx = workspan.index(conn)
    assert _frag(a2) == workspan.list_frag(idx[c["a2"]], c["a2"])
    assert _frag(a2).startswith(f"일 아직 · 막는 것 #{c['b2']} · 이슈 닫힘 ")


def test_waiting_row_is_counted_in_its_own_section_and_not_in_the_menu(conn, cold, five):
    c, rows = five, _build(conn)
    a2 = _row(rows, c["a2"])
    without = [r for r in rows if r is not a2]
    n, m = fv.bucket_counts(rows), fv.bucket_counts(without)
    assert fv.count_slot(a2) == "block" and n["block"] == m["block"] + 1 and dict(n, block=0) == dict(m, block=0)     # 막힘 칸만 센다(이슈 #20619)
    assert a2 not in fv.counted_rows(rows) and fv.tab_counts(rows) == fv.tab_counts(without)
    assert a2 not in fv.counted_rows([dict(a2, bucket="me")])     # 「내 차례」 묶음에 서도 메뉴 수(탭 셈)에 안 든다


def test_waiting_row_html_stage_mark_title_and_filter_hook(conn, cold, five):
    """단계 열 「닫힘」(흐리지 않음), 앞자리 막힘 표지 「막힘」, 꼬리 `title` 에 막는 것 번호(판단 57)."""
    c, rows = five, _build(conn)
    a2 = _row(rows, c["a2"])
    html = fv.row_html(a2)
    assert a2.get("stage") and '<b class="wf-sw blk">막힘</b>' in html and fv.WAIT_STAGE == "닫힘"
    assert 'aria-label="막힘" title="막힘">block</span>' in html
    assert "wf-row wwait" in html and "wf-row done" not in html
    assert f"\n막는 것: #{c['b2']}" in fv.st_title(a2) and f"막는 것: #{c['b2']}" in html
    # 처음 이슈가 열린 행(경우 1) title 에도 막는 것 번호 전부, 남겨 둔 것은 띄우기 전 문장과 함께
    assert fv.st_title(_row(rows, c["a1"])).endswith(f"\n막는 것: #{c['a1']} · #{c['b1']}")
    assert fv.st_title(_row(rows, c["a1b"])).endswith(f"남겨 둔 것: #{c['l1b']}{workspan.LEFT_TITLE_TAIL}")
    # 닫힌 행 단계 낱말은 흐린 그대로
    a3 = fv.row_html(_row(rows, c["a3"]))
    assert fv.WAIT_STAGE not in a3.split('class="wf-t"')[0]
    whole = fv.render_list(rows)
    sec = whole[whole.index('id="wf-g-wait"'):]
    pill = sec[sec.index('<h2'):sec.index('</h2>')]
    assert f">{fv.bucket_counts(rows)['wait']}<" in pill


def test_recent_done_orders_first_issue_by_work_end(conn, cold, five):
    """경우 3·5(판단 55) — 일이 끝난 처음 이슈 행은 일 끝 시각이 차례 열쇠다. a3 는 z 보다 먼저 닫혔지만 일은 z 뒤에 끝났다."""
    c, rows = five, _build(conn)
    a3, z, a5 = _row(rows, c["a3"]), _row(rows, c["z"]), _row(rows, c["a5"])
    assert a3["bucket"] == z["bucket"] == a5["bucket"] == "done"
    assert a3["verdict"] == z["verdict"] == "end"
    assert a3["work_end"] > a3["done_at"] and rows.index(a3) < rows.index(a5) < rows.index(z)
    # 경우 5 — 남겨 둔 것은 후속이 아니다(11절): [인계] 로그가 가리켜도 「띄울 차례」로 올라가지 않는다
    import donefacts
    assert (c["l5"], donefacts.VIA_LOG) in donefacts.followups(conn, [c["a5"]])[c["a5"]]     # 재료에는 있다
    assert a5["verdict"] == "end" and c["l5"] not in [f["id"] for f in a5["fups"]]


def test_done_cap_cuts_by_the_same_work_end_key(conn, cold, five):
    """`DONE_CAP` 자르기도 같은 열쇠 — 혼자 닫힌 이슈 다섯이 a3 의 닫힘보다 늦고 일 끝보다 이르면 a3 가 남고 가장 이른 것이 잘린다."""
    c = five
    late = [_issue(conn, f"채움 {n}", age=48) for n in range(flow.DONE_CAP)]
    for n, i in enumerate(late):
        _close(conn, i, 20 + n)
    rows = _build(conn)
    end = [r["iid"] for r in rows if r["bucket"] == "done" and r.get("verdict") == "end"]
    assert len(end) == flow.DONE_CAP and c["a3"] in end and c["a5"] in end
    assert c["z"] not in end and late[-1] not in end


def test_chain_member_first_is_unfolded_above_the_open_child(conn, cold):
    """부모 칸으로 이은 일 — 닫힌 처음 이슈가 열린 자식 사슬 행에 접히지 않고(`collapse_chains(keep=)`) 그 바로 위에 선다. 사슬 행은 그대로다."""
    a = _issue(conn, "부모", age=100)
    b = _issue(conn, "자식", age=90, parent=a)
    _close(conn, a, 50)
    rows = _build(conn)
    ra, rb = _row(rows, a), _row(rows, b)
    assert ra["work_wait"] and ra["member_ids"] == [a] and rb["member_ids"] == [a, b] and rb["root_id"] == a
    assert rows.index(ra) + 1 == rows.index(rb) and not [r for r in rows if r.get("exc")]
    assert _frag(ra) == workspan.list_frag(workspan.index(conn)[a], a)
    # 사슬 접기는 keep 을 안 주면 지금 그대로다
    plain = tracker.collapse_chains(conn, [tracker.get(conn, a)])
    assert [r["id"] for r in plain] == [b]
    kept = tracker.collapse_chains(conn, [tracker.get(conn, a)], keep=frozenset({a}))
    assert sorted(r["id"] for r in kept) == [a, b] and next(r for r in kept if r["id"] == a)["_work_keep"]


def test_waiting_row_without_listed_blocker_stands_at_wait_top(conn, cold, five):
    """막는 것이 목록에 하나도 없으면(보관) 대기 묶음 맨 위."""
    c = five
    conn.execute("UPDATE issue SET archived_until=? WHERE id=?", ("2999-01-01", c["b2"]))
    conn.commit()
    rows = _build(conn)
    a2 = _row(rows, c["a2"])
    wait = [r for r in rows if r["bucket"] == "wait"]
    assert a2["work_wait"] and wait[0] is a2


def test_one_panel_and_other_collects_are_unchanged(conn, cold, five):
    """일 요약은 차례별 보기만 읽는다 — 할 일·메뉴 수 재료(`done_facts` 거짓)에는 `works` 가 없고 「일 아직」 행도 없다."""
    got = flow.collect(conn, branches=False, pins=True)
    assert "works" not in got
    got.pop("notes"), got.pop("stale")
    assert not [r for r in flow.rows(**got) if r["work_wait"]]


def test_waiting_row_follows_its_blocker_into_my_turn_folds():
    """내 차례 안에서 막는 것 줄이 「n일 넘은 띄울 차례」 접이에 들면 「일 아직」 행도 그 접이 안 바로 위에 선다. 메뉴 「내 차례」 줄
    (`me_order`)에는 안 든다."""
    def r(iid, **kw):
        return {"iid": iid, "bucket": "me", "pin": False, "other": "", "work_wait": False, "old_relaunch": False,
                "rc_only": False, "round_said": False, **kw}
    fresh, wait, said = r(1), r(2, work_wait=True), r(3, old_relaunch=True, round_said=True)
    head, opened, folded, today, s, cut = fv._me_parts([fresh, wait, said])
    assert head == [fresh] and s == [wait, said] and not (opened or folded or today or cut)
    assert fv.me_order([fresh, wait, said]) == [fresh, said]
    lone = r(4, work_wait=True)                          # 막는 것 줄이 내 차례 자리 밖(다른 칸 몫)이면 다른 까닭 행 끝
    assert fv._me_parts([lone, r(5, other="dec"), fresh])[0] == [fresh, lone]


# ── 고침 1회차(리뷰 task-11-review.md) ────────────────────────────────────────

def _ledger(status):
    import pan_ledger
    return (f"{pan_ledger.BEGIN}\n## 판 장부\n크기: M\n판수: 1\n\n### 판 1/1 — 재기\n크기: S\n{status}\n"
            f"{pan_ledger.END}\n")


def test_waiting_row_above_a_reserved_blocker_does_not_break_the_list(conn, cold):
    """막는 것이 예약 묶음에 서면 「일 아직」 행도 예약 묶음의 그 줄 바로 위다(판단 45). 닫힌 행이라 예약 열쇠(`turn`)가 없어도 목록이
    넘어지지 않는다(리뷰 Critical 1 — `_sort_key` 의 `r["turn"]["at"]`)."""
    import pan_ledger
    day = (datetime.date.today() + datetime.timedelta(days=6)).isoformat()
    a = _issue(conn, "처음", age=100)
    b = _issue(conn, "예약된 막는 것", age=90, came_from=a)
    _launch(conn, a, 99)
    _launch(conn, b, 80)
    _close(conn, a, 50)
    conn.execute("UPDATE issue SET body=?, state='hold' WHERE id=?", (_ledger(f"상태: 기다림 {day} — 이레 지켜보기"), b))
    conn.commit()
    tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=b, detail=f"1:{day}")
    rows = _build(conn)
    ra, rb = _row(rows, a), _row(rows, b)
    assert rb["bucket"] == "resv" and ra["work_wait"] and ra["bucket"] == "resv" and ra["turn"] is None
    assert rows.index(ra) + 1 == rows.index(rb)
    html = fv.render_list(rows)
    # 막힌 행(a)은 막힘 칸에, 막는 것(b)은 기다림 칸에 선다(이슈 #20619). 짜임 `under` 면 막는 것 바로 밑이다
    resv, block = html[html.index('id="wf-g-resv"'):html.index('id="wf-g-block"')], html[html.index('id="wf-g-block"'):]
    assert f'data-key="issue-{a}"' in block and f'data-key="issue-{b}"' not in block
    assert f'data-key="issue-{b}"' in resv and f'data-key="issue-{a}"' not in resv
    under = fv.render_list(rows, layout="under")
    assert 'id="wf-g-block"' not in under and under.index(f'data-key="issue-{b}"') < under.index(f'data-key="issue-{a}" data-under')


def test_handed_off_first_issue_with_only_left_followups_is_not_missing(conn, cold, five):
    """경우 5 처음 이슈가 인계로 닫히고 인계가 가리킨 것이 남겨 둔 것뿐이면 「후속 못 찾음」이 아니다(리뷰 Important 1)."""
    c = five
    conn.execute("UPDATE issue SET end_kind='인계' WHERE id=?", (c["a5"],))
    conn.commit()
    a5 = _row(_build(conn), c["a5"])
    assert a5["verdict"] == "end" and a5["fups"] == [] and a5["fu_missing"] is False
    assert fv.FU_MISSING not in fv.row_html(a5)
    # 인계가 가리킨 것을 정말 못 찾은 닫힌 이슈는 그대로 「후속 못 찾음」이다
    lone = _issue(conn, "인계로 닫힌 혼자", age=20)
    _close(conn, lone, 3)
    conn.execute("UPDATE issue SET end_kind='인계' WHERE id=?", (lone,))
    conn.commit()
    assert _row(_build(conn), lone)["fu_missing"] is True


def test_panel_row_of_a_closed_first_issue_with_pending_work_is_not_done(conn, cold, five):
    """오른쪽 판(`flow.one(exc=True)`)도 목록과 같은 「일 아직」 행이다 — 최근 끝남·체크·「끝남」이 아니라 시계·「닫힘」·조각(controller 판정).
    떼어 낸 꼴(부모 칸 자식이 막는다)과 이어 생긴 것이 막는 꼴 둘 다."""
    import flow_view
    c = five
    p = _issue(conn, "부모", age=100)
    kid = _issue(conn, "자식", age=90, parent=p)
    _close(conn, p, 50)
    for iid in (c["a2"], p):
        row = flow.one(conn, iid, exc=True)
        assert row["iid"] == iid and row["work_wait"] and row["bucket"] != "done" and row["verdict"] == ""
        assert row["lead"] == "block"
        assert _frag(row) == workspan.list_frag(workspan.work_of(conn, iid), iid)
        assert _frag(row).startswith("일 아직 · 막는 것 #")
    # 판 머리도 같은 낱말 — 단계 「닫힘」과 조각, 「끝남」 아님
    import issues as _i  # noqa: F401 — 판이 부르는 늦은 import 재료
    code, html = flow_view.render_panel("TOK", c["a2"])
    assert code == 200 and "data-fail" not in html
    head = _vt(html)
    assert f"<b>{fv.BLOCK_WORD}</b>" in head and f"<b>{fv.WAIT_WORD}</b> — <a href=" in head and "끝남" not in head
    # 열린 이슈·일이 끝난 처음 이슈의 판은 지금 그대로다
    assert not flow.one(conn, kid, exc=True)["work_wait"]
    assert flow.one(conn, c["a3"], exc=True)["bucket"] == "done"


# ── 머지 전 리뷰 고침(final-review.md) ────────────────────────────────────────

def _vt(html):
    """판 머리 값 표(이슈 #20284 S4) — 조각 글은 머리 문단(`.wf-dm`)이 아니라 제목 아래 이 표의 줄이다."""
    at = html.index('<dl class="wf-vt">')
    return html[at:html.index("</dl>", at)]


def _panel_head(iid):
    code, html = fv.render_panel("TOK", iid)
    assert code == 200 and "data-fail" not in html
    return html, _vt(html)


def _vt_dd(head, key):
    import re
    m = re.search(rf'<div data-vt="{key}"><dt>[^<]+</dt><dd>(.*?)</dd></div>', head, re.S)
    return m.group(1) if m else None


def _link(n):
    import ui
    return f'<a href="{ui.addr(f"/issues/{n}")}">#{n}</a>'


def test_panel_of_case5_first_agrees_with_the_list_row(conn, cold, five):
    """리뷰 Important 1 — 경우 5 처음 이슈의 판(`flow.one(exc=True)`)이 목록 행과 같은 판정·후속·조각을 낸다. 남겨 둔 것(l5)은 판에서도
    후속이 아니다(decisions.md 11절 — 넣으면 「띄울 차례」로 올라간다)."""
    c = five
    listed = _row(_build(conn), c["a5"])
    row = flow.one(conn, c["a5"], exc=True)
    assert row["verdict"] == listed["verdict"] == "end"
    assert [f["id"] for f in row["fups"]] == [f["id"] for f in listed["fups"]] == []
    frag = _frag(listed)
    assert frag.endswith(" · 남겨 둠 1건") and _frag(row) == frag
    html, head = _panel_head(c["a5"])
    assert _vt_dd(head, "left").startswith(_link(c["l5"]))                # 「남겨 둠 1건」의 번호 — 일 끝 시각은 값 표 뒤 일 두 줄(`wk-span`)이다
    assert html.index('<dl class="wf-vt">') < html.index('class="wk-span"')
    lines = html[html.index('class="wf-ls"'):]
    assert f"#{c['l5']}" not in lines.split('class="wf-sub"')[0]          # 판 줄에 남겨 둔 것이 후속으로 서지 않는다


def test_panel_of_a_member_row_carries_the_first_fragment(conn, cold, five):
    """구성원 행이 실은 일은 목록과 같은 「처음 #N」 조각이고(리뷰 Important 1), 판 머리 값 표에는 그 번호 링크의 「처음 이슈」 줄이 선다(이슈 #20284 S4)."""
    c = five
    want = f"처음 #{c['a1']}"
    assert _frag(_row(_build(conn), c["b1"])) == want
    assert _frag(flow.one(conn, c["b1"], exc=True)) == want
    _html, head = _panel_head(c["b1"])
    assert _vt_dd(head, "first").startswith(_link(c["a1"]))


def test_panel_of_case3_first_keeps_the_work_end_key(conn, cold, five):
    """`work_of` 꼴 요약(`first` 가 dict)에서도 일 끝 차례 열쇠(`work_end`)가 선다 — `brief_first` 로 비교한다(리뷰 Two-State 틈)."""
    c = five
    listed = _row(_build(conn), c["a3"])
    row = flow.one(conn, c["a3"], exc=True)
    assert listed["work_end"] and row["work_end"] == listed["work_end"] > row["done_at"]


def test_detail_head_row_does_not_load_the_work(conn, cold, five):
    """상세 머리(`next_action`, exc 거짓)는 지금처럼 일을 싣지 않는다 — 판만 목록과 맞춘다."""
    assert flow.one(conn, five["a5"])["work"] is None


def test_pinned_detached_first_issue_stands_once_in_the_pinned_section(conn, cold):
    """리뷰 Minor — 고정한 처음 이슈가 닫혔고 부모 칸 자식이 열려 있으면 떼어 낸 행만 고정이다. 사슬 행은 그 고정을 물려받지 않는다."""
    a = _issue(conn, "고정 부모", age=100)
    b = _issue(conn, "열린 자식", age=90, parent=a)
    _close(conn, a, 50)
    tracker.set_pinned(conn, a, True)
    rows = _build(conn)
    ra, rb = _row(rows, a), _row(rows, b)
    assert ra["work_wait"] and ra["pin"] and not rb["pin"]
    assert [r["iid"] for r in rows if r.get("pin")] == [a]
    # 자식을 고정하면 사슬 행이 제 고정으로 선다
    tracker.set_pinned(conn, b, True)
    rows = _build(conn)
    assert sorted(r["iid"] for r in rows if r.get("pin")) == sorted([a, b])


def test_index_failure_does_not_kill_the_by_turn_list(conn, cold, five, monkeypatch, capsys):
    """리뷰 Minor — 일 색인이 터지면 차례별 목록은 일 없이 서고(`workspan.safe_index`) stderr 에 한 줄 남는다."""
    def boom(conn):
        raise RuntimeError("색인 깨짐")
    monkeypatch.setattr(workspan, "index", boom)
    rows = _build(conn)
    assert _row(rows, five["z"]) and not [r for r in rows if r.get("work")]
    err = capsys.readouterr().err
    assert "[workspan] flow.collect" in err and "색인 깨짐" in err
