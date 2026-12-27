"""이슈 상세 머리 줄의 예약·지난 예약·닫을 차례·끊김(이슈 #20018, 판 1 작업 6, 시안 5절) — 두 문장과 머리 알약·칩의 낱말.

첫 문장이 언제 또는 누구 차례와 남은 것을, 둘째 문장이 까닭과 할 일을 말한다. 낱말은 목록과 같다."""
import datetime as dt
import re

import pytest

import flow_view
import issues
import next_view as nv
import pan_ledger
import tracker
from test_next_view import _head, _launch_forms, _ok_sessions, alive, conn  # noqa: F401 — 픽스처

HEADS = "월화수목금토일"


def _day(n):
    return (dt.date.today() + dt.timedelta(days=n)).isoformat()


def _body(*status):
    pans = "".join(f"\n### 판 {i}/{len(status)} — 판 {i}\n크기: S\n상태: {s}\n" for i, s in enumerate(status, 1))
    return f"{pan_ledger.BEGIN}\n## 판 장부\n크기: M\n판수: {len(status)}\n{pans}{pan_ledger.END}\n"


def _mk(conn, *status, state="open", sessions=0, tags="", **kw):
    i = tracker.create(conn, "트랙", size="M", body=_body(*status) if status else "", tags=tags, **kw)
    if state != "open":
        tracker.update(conn, i, state=state)
        if state == "hold":
            tracker.add_event(conn, pan_ledger.WAIT_BLOCK_EV, issue_id=i, detail="1:x")
    for n in range(sessions):
        tracker.add_session(conn, i, f"s{n}", "", f"a000000{n}")
    return i


def _txt(h):
    """결론 두 문장."""
    return re.findall(r'<span class="dg-[fs]">(.*?)</span>', h)


@pytest.mark.parametrize("state", ["hold", "doing"])
def test_reserved_line_says_when_and_that_nothing_is_to_do(conn, alive, state):     # noqa: F811
    d = _day(6)
    i = _mk(conn, "끝남 abc1234", f"기다림 {d} — 이레 지켜보기", state=state, sessions=2)
    line, fold = _head(conn, i)
    week = HEADS[dt.date.fromisoformat(d).weekday()]
    assert _txt(line) == [f"{d[5:]} 에 다시 돈다 — 2판 중 1판 남음",
                          f"판 2 · {week}요일 08:00 에 3회차가 뜬다. 지금 할 일은 없다"]
    assert 'data-kind="resv"' in line and "k-resv" in line and ">event<" in line
    assert "<form" not in line and fold.startswith('<details class="lfold"')


@pytest.mark.parametrize("n,when", [(0, "오늘 08:00"), (1, "내일 08:00")])
def test_reserved_line_near_days(conn, alive, n, when):                              # noqa: F811
    i = _mk(conn, f"기다림 {_day(n)} — 재기")
    assert _txt(_head(conn, i)[0])[0] == f"{when} 에 돈다 — 1판 중 1판 남음"             # 한 번도 안 돈 이슈는 「다시」가 아니다


@pytest.mark.parametrize("status", [(), ("진행", "진행")], ids=["no-ledger", "two-open"])
def test_row_reservation_line_names_no_pan(conn, alive, status):                      # noqa: F811
    """장부 없이 적은 예약은 판을 말하지 않는다."""
    d = _day(6)
    i = _mk(conn, *status, state="doing", sessions=2)
    tracker.resv_set(conn, i, d, "")
    week = HEADS[dt.date.fromisoformat(d).weekday()]
    assert _txt(_head(conn, i)[0]) == [f"{d[5:]} 에 다시 돈다", f"{week}요일 08:00 에 3회차가 뜬다. 지금 할 일은 없다"]
    tracker.resv_set(conn, i, _day(-3), "")
    tracker.resv_woke(conn, i, _day(-3), "backstop")
    assert _txt(_head(conn, i)[0])[:2] == [f"지난 예약 — {_day(-3)[5:]} 08:00 에 못 떴다",
                                           f"까닭: {nv.reserve.WHY_BACKSTOP}. 3회차를 띄울 차례다"]


def test_past_line_keeps_the_launch_button(conn, alive):                              # noqa: F811
    d = _day(-3)
    i = _mk(conn, f"기다림 {d} — 재기", state="doing", sessions=1)
    line, _f = _head(conn, i)
    assert _txt(line)[:2] == [f"지난 예약 — {d[5:]} 08:00 에 못 떴다", "까닭: 그때 깨운 기록이 없다 · 다음 차례(10분 안) 에 뜬다. 2회차를 띄울 차례다"]
    assert len(_launch_forms(line)) == 1 and 'class="btn sm"' in line and "k-past" in line
    tracker.add_log(conn, i, f"{pan_ledger.WAKE_TAG} 판 1 {d} — launched")
    assert _txt(_head(conn, i)[0])[0] == f"지난 예약 — {d[5:]} 에 떴는데 날짜가 그대로다"


def test_close_line_offers_close_and_no_launch(conn, alive):                          # noqa: F811
    i = _mk(conn, "끝남 abc1234", "끝남 abc1235", "끝남 abc1236", state="hold", sessions=1)
    line, fold = _head(conn, i)
    assert _txt(line) == ["다 끝났는데 안 닫혔다 — 3판 모두 끝남",
                          "남은 판도 예약도 없어 저절로 돌지 않는다. 결과를 보고 닫는다"]
    assert not _launch_forms(line) and f'action="/issues/{i}/state"' in line and 'name="state" value="done"' in line
    assert "완료로 닫기" in line and fold


def test_event_reservation_line(conn, alive):                                         # noqa: F811
    pre = tracker.create(conn, "선행", size="S")
    i = _mk(conn, tags="wait:merge", parent_id=pre)
    line, _f = _head(conn, i)
    who = f"#{pre}"
    assert _txt(line) == [f"{who} {nv._hex_josa(who)} 머지되면 돈다", "머지가 들어가는 대로 1회차가 뜬다. 지금 할 일은 없다"]
    assert ">account_tree<" in line and "<form" not in line
    p = _mk(conn, tags="wait:push")
    assert _txt(_head(conn, p)[0])[0] == "다음 push 뒤에 돈다"


def test_blocked_launch_line_never_ran(conn, alive):                                  # noqa: F811
    """#1736 — 발사가 막힌 이슈는 열림 + 「사람이 띄울 판」 표식이고(`issues.launch_ready_now`), 한 번도 안 돌았어도 띄울 차례다.
    사람이 보류하면 그 말이 먼저다."""
    i = _mk(conn, tags=tracker.NO_LAUNCH_TAG)
    tracker.add_log(conn, i, "[발사 실패] launch-blocked: 프리플라이트 실패 — x — 사람 차례")
    line, _f = _head(conn, i)
    assert _txt(line)[0] == "띄울 차례 — 자동 발사가 막혀 한 번도 안 돌았다" and "보류" not in line
    assert "launch-blocked: 프리플라이트 실패" in line[line.index('class="dg-rec"'):]
    assert len(_launch_forms(line)) == 1 and "멈춤" not in line
    tracker.update(conn, i, state="hold")
    line, _f = _head(conn, i)
    assert _txt(line)[0].startswith("보류 — ") and "띄울 차례" not in line


def test_landed_line_does_not_fill_the_launch_button(conn, alive):                    # noqa: F811
    i = _mk(conn, sessions=1)
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", (_day(-9) + "T09:00:00", i))
    rid = tracker.merge_req_create(conn, i, f"i{i}-x", "초록")
    tracker.merge_req_mark(conn, rid, "merged")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (_day(-8) + "T10:30:00", rid))
    conn.commit()
    line, _f = _head(conn, i)
    assert _txt(line)[:2] == ["닫을지 정할 차례 — 머지는 들어갔다",
                              f"{_day(-8)[5:]} 10:30 에 머지된 뒤 열려 있다. 저절로 다시 돌지 않는다"]
    (_a, _at, form), = _launch_forms(line)
    assert 'class="btn sm"' not in form and "다시 띄우기" in form          # 채운 단추는 닫기다


def test_open_decision_and_report_still_come_first(conn, alive):                      # noqa: F811
    i = _mk(conn, f"기다림 {_day(6)} — 재기", state="doing", sessions=1)
    tracker.add_decision(conn, i, title="q", body="b", options=["가", "나"])
    assert 'data-kind="ask"' in _head(conn, i)[0]


def test_unknown_registry_never_says_past_or_close(conn, alive):                      # noqa: F811
    for st in (f"기다림 {_day(-3)} — 재기", "끝남 abc1234"):
        line, _f = _head(conn, _mk(conn, st), registry=(None, "등록부 깨짐"))
        assert "지난 예약" not in line and "안 닫혔다" not in line and "세션이 살았는지 못 읽었다" in line and "<form" not in line


def test_closed_member_page_is_not_handed_the_open_members_turn(conn, alive):         # noqa: F811
    root = tracker.create(conn, "시작", size="S")
    kid = tracker.create(conn, "후속", size="S", parent_id=root)
    tracker.add_log(conn, kid, "[발사 실패] launch-blocked: 프리플라이트 실패 — x")
    tracker.update(conn, root, state="done")
    line, _f = _head(conn, root)
    # 시작 이슈는 닫혔고 열린 후속이 그 일을 막는다 — 처음 이슈의 닫힘은 「끝남」이 아니라 「이 이슈 몫은 끝남」이다(#20134 판단 44, #20621)
    assert _txt(line)[0].startswith("이 이슈 몫은 끝남 · ") and not _launch_forms(line)


# ── 머리 알약과 칩 ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status,word", [(f"기다림 {_day(6)} — 재기", f"예약 {_day(6)[5:]}"), ("끝남 abc1234", "닫을 차례"),
                                         (f"기다림 {_day(-3)} — 재기", f"지난 예약 {_day(-3)[5:]}")], ids=["예약", "닫을 차례", "지난 예약"])
def test_head_tail_and_panel_head_use_the_list_word(conn, alive, status, word):             # noqa: F811
    i = _mk(conn, status, state="hold")
    conn.commit()
    h = issues.render_issue_detail("T", i)
    h = h[1] if isinstance(h, tuple) else h
    state = re.search(r'<button[^>]*data-v-open="state".*?</button>', h, re.S).group(0)
    shown = re.sub(r'<span class="msr[^>]*>[^<]*</span>|<[^>]+>', "", state).strip()      # 보이는 것은 목록의 낱말이고
    assert shown == word and f'aria-label="상태 {word}, 저장된 상태 보류' in state      # 낭독 이름이 저장된 상태도 말한다
    panel = flow_view.render_panel("T", i)[1]
    # 목록의 까닭(#20145 r2 7절 — 까닭 한 덩이가 표지 색)은 머리 아래 값 표 「지금」 줄에 선다(#20284 이 머리에서 값 표로 옮겼다),
    # 「값 고치기」는 저장된 상태
    now = panel.split('<div data-vt="now">')[1].split("</div>")[0]
    assert re.search(f'<span class="nw-k st-[a-z]+">{word}( · [^<]*)?</span>', now) and "<small>보류 · " in panel


def test_head_pill_after_a_normal_round_end(conn, alive):                             # noqa: F811
    """회차가 보통으로 끝난 진행 이슈는 알약도 「띄울 차례」다(결정 20018.5). 안 돈 이슈와 세션을 못 읽은 때는 저장된 상태다."""
    i, never = _mk(conn, state="doing", sessions=2), _mk(conn, state="doing")
    conn.commit()
    for iid, live, want in ((i, set(), "띄울 차례"), (i, None, "진행"), (never, set(), "진행")):
        st = issues.chain_state.build(conn, iid, live=live)
        assert st["open"][0]["kind"] == "idle", st["open"]
        pill = issues._head_pill(st, tracker.get(conn, iid))
        assert want in pill and ("진행" in pill) == (want == "진행"), pill
