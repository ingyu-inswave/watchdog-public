"""묵은 이슈 주 1회 정리 카드(이슈 #20259 설계 5) — 대상 규칙, 카드, 답 옮기기. 날짜는 지금에서 뺀 상대값이다."""
import datetime

import pytest

import batch
import disposition
import launchgate
import stalesweep
import tracker

SILENT = (lambda *a, **k: (True, ""))


def _ago(days):
    return (datetime.datetime.now() - datetime.timedelta(days=days)).isoformat(timespec="seconds")


def _stale(conn, title="묵은 것", days=10, **kw):
    tracker.set_src("web", "test_stalesweep")
    try:
        iid = tracker.create(conn, title, size="S", **kw)
    finally:
        tracker.clear_src()
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (_ago(days), iid))
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (_ago(days), iid))
    conn.commit()
    return iid


def _age(conn, iid, days=10):
    """손댄 뒤 다시 묵힌다 — 상태 바꾸기·보관 같은 쓰기가 `updated` 나 로그 시각을 지금으로 올린다."""
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (_ago(days), iid))
    conn.execute("UPDATE issue_log SET at=? WHERE issue_id=?", (_ago(days), iid))
    conn.commit()


def _ids(conn):
    return [r["id"] for r in stalesweep.candidates(conn)]


def test_only_never_launched_open_issues_past_seven_days(conn):
    old, young = _stale(conn, days=10), _stale(conn, days=3)
    ran = _stale(conn, days=10)
    tracker.add_session(conn, ran, "t", bg_id="cafe0001", claude_sid="sid-x", origin="launch")
    held = _stale(conn, days=10)
    tracker.update(conn, held, state="hold")
    _age(conn, held)
    _age(conn, ran)
    assert _ids(conn) == [old]


def test_recent_log_keeps_an_issue_out(conn):
    iid = _stale(conn)
    tracker.add_log(conn, iid, "손댔다")
    assert _ids(conn) == []


@pytest.mark.parametrize("why", ["pinned", "archived", "recheck", "resv", "decision", "dep", "card", "audit", "req", "idea"])
def test_exclusions(conn, why):
    iid = _stale(conn, tags={"card": stalesweep.TAG, "audit": disposition.AUDIT_TAG}.get(why, ""),
                 kind="idea" if why == "idea" else "normal")
    if why == "pinned":
        tracker.set_pinned(conn, iid, 1)
    elif why == "archived":
        assert tracker.archive(conn, iid, (datetime.date.today() + datetime.timedelta(days=5)).isoformat())
    elif why == "recheck":
        # 다시 챙길 날은 날짜가 지나도 잡혀 있다(`recheck.held` 규칙 가) — 보관 날짜 갈래와 가르려고 날짜를 지난 날로 돌린다
        later = (datetime.date.today() + datetime.timedelta(days=5)).isoformat()
        assert tracker.recheck_set(conn, iid, later, datetime.date.today().isoformat(), "확인") is not None
        conn.execute("UPDATE issue SET archived_until=? WHERE id=?", ((datetime.date.today() - datetime.timedelta(days=1)).isoformat(), iid))
    elif why == "resv":
        assert tracker.resv_set(conn, iid, (datetime.date.today() + datetime.timedelta(days=3)).isoformat(), "조건")
    elif why == "decision":
        tracker.add_decision(conn, iid, title="물음", body="물음")
    elif why == "dep":
        assert tracker.add_dep(conn, iid, _stale(conn, days=1)) is None
    elif why == "req":
        conn.execute("UPDATE issue SET is_req=1 WHERE id=?", (iid,))
    _age(conn, iid)
    assert iid not in _ids(conn)


def test_exclusion_cases_are_not_excluded_by_age_alone(conn):
    """위 빼기 시험의 짝 — 같은 꾸밈에서 빼는 까닭만 없으면 대상이다(묵힘이 우연히 빼는 것이 아님을 보인다)."""
    iid = _stale(conn)
    _age(conn, iid)
    assert _ids(conn) == [iid]


def test_no_candidates_no_card(conn):
    assert stalesweep.run(conn, emit=SILENT) == (True, "묵은 이슈 0건 — 카드 없음")
    assert conn.execute("SELECT COUNT(*) FROM issue WHERE instr(tags, ?)", (stalesweep.TAG,)).fetchone()[0] == 0


def test_card_lists_oldest_first_without_default(conn):
    a, b = _stale(conn, "나중", days=8), _stale(conn, "먼저", days=20)
    ok, line = stalesweep.run(conn, emit=SILENT)
    card = stalesweep.card_issue(conn)
    (d,) = tracker.unanswered_decisions(conn, card)
    d = tracker.get_decision(conn, d["id"])
    assert ok and d["title"] == stalesweep.TITLE and d["default_opt"] is None
    assert d["body"].index(f"#{b} 먼저") < d["body"].index(f"#{a} 나중")
    assert "선택지 밖 답에 닫을 번호" in d["body"]
    assert tracker.get(conn, card)["owner"] == "me"


def test_card_notice_marks_the_decision_and_dedups_per_card(conn):
    """폰까지 간 알림은 결정에 알린 시각을 박고, dedup 은 카드(결정)마다다 — 같은 날 갈음한 새 카드도 알린다."""
    _stale(conn)
    sent = []
    stalesweep.run(conn, emit=lambda *a, **k: sent.append(k) or (True, ""))
    stalesweep.run(conn, emit=lambda *a, **k: sent.append(k) or (True, ""))
    card = stalesweep.card_issue(conn)
    dids = [r["id"] for r in conn.execute("SELECT id FROM issue_decision WHERE issue_id=? ORDER BY id", (card,))]
    assert [k["dedup"] for k in sent] == [f"stale_sweep:{d}" for d in dids] and len(set(dids)) == 2
    assert [k["refs"] for k in sent] == [{"decisions": [d]} for d in dids]
    assert all(tracker.get_decision(conn, d)["notified_at"] for d in dids)


def test_card_notice_not_delivered_leaves_the_decision_unmarked(conn):
    _stale(conn)
    stalesweep.run(conn, emit=lambda *a, **k: (False, "quiet"))
    (d,) = tracker.unanswered_decisions(conn, stalesweep.card_issue(conn))
    assert tracker.get_decision(conn, d["id"])["notified_at"] is None


def test_card_issue_reuses_only_an_open_one(conn):
    """진행·보류로 옮긴 카드 이슈는 다시 쓰지 않는다 — 열린 카드 이슈가 없으면 새로 만든다."""
    first = stalesweep.card_issue(conn)
    assert stalesweep.card_issue(conn) == first
    tracker.update(conn, first, state="hold")
    second = stalesweep.card_issue(conn)
    assert second != first and tracker.get(conn, second)["state"] == "open"


def test_new_card_replaces_the_unanswered_one(conn):
    _stale(conn)
    stalesweep.run(conn, emit=SILENT)
    card = stalesweep.card_issue(conn)
    (first,) = tracker.unanswered_decisions(conn, card)
    stalesweep.run(conn, emit=SILENT)
    assert tracker.get_decision(conn, first["id"])["state"] == "dropped"
    assert len(tracker.unanswered_decisions(conn, card)) == 1
    assert any("새 목록으로 갈음했다" in r["text"] for r in tracker.logs(conn, card))


def _card(conn):
    stalesweep.run(conn, emit=SILENT)
    card = stalesweep.card_issue(conn)
    (d,) = tracker.unanswered_decisions(conn, card)
    return card, d["id"]


def _answer(conn, did, opt=None, text="x"):
    """`opt` 는 보기 글(`stalesweep.OPT_*`) — 카드마다 보기 번호가 달라 글로 그 카드의 번호를 찾는다. None 이면 선택지 밖 답."""
    if isinstance(opt, str):
        opt = tracker.decision_options(tracker.get_decision(conn, did)).index(opt) + 1
    tracker.answer_decision(conn, did, answer=text, answer_opt=opt, by="user")


def _card_logs(conn, card):
    return [r["text"] for r in tracker.logs(conn, card)]


def test_title_dash_stays_on_one_line_and_is_still_listed(conn):
    """결정 본문은 「 — 」에서 줄을 가른다 — 제목의 줄표가 한 이슈를 두 줄로 쪼개지 않는다(사본 실측 #1802)."""
    iid = _stale(conn, "카드 줄 — 뒤쪽 제목")
    stalesweep.run(conn, emit=SILENT)
    (d,) = tracker.unanswered_decisions(conn, stalesweep.card_issue(conn))
    body = tracker.get_decision(conn, d["id"])["body"]
    (line,) = [ln for ln in body.splitlines() if ln.startswith(f"#{iid} ")]
    assert " — " not in line and "카드 줄 – 뒤쪽 제목" in line
    assert stalesweep._listed(body) == [iid]


def test_title_sentence_end_stays_on_one_line(conn):
    """제목 끝이나 가운데의 「다. 」도 카드에서 한 이슈를 두 줄로 쪼개지 않는다(사본 실측 #2034 「… 문의 입니다.」)."""
    import decisions
    a = _stale(conn, "테스트 문의 입니다.")
    b = _stale(conn, "옮겼다. 그리고 남은 것")
    stalesweep.run(conn, emit=SILENT)
    (d,) = tracker.unanswered_decisions(conn, stalesweep.card_issue(conn))
    body = tracker.get_decision(conn, d["id"])["body"]
    shown = decisions.bg_lines_nl(body)
    for iid in (a, b):
        (line,) = [ln for ln in shown if ln.startswith(f"#{iid} ")]
        assert "· S · " in line, line
    assert sorted(stalesweep._listed(body)) == sorted([a, b])


def test_option_one_closes_the_whole_list_as_cut(conn):
    a, b = _stale(conn), _stale(conn)
    card, did = _card(conn)
    _answer(conn, did, stalesweep.OPT_ALL)
    assert stalesweep.apply_answers() == (2, 0)
    for iid in (a, b):
        row = tracker.get(conn, iid)
        assert (row["state"], row["end_kind"]) == ("done", "절단")
        assert any(r["text"].startswith(f"{stalesweep.LOG_HEAD} 주간 정리 카드({card}.") for r in tracker.logs(conn, iid))
    assert stalesweep.apply_answers() == (0, 0)                     # 멱등 — 적용 줄이 표지다
    assert sum(t.startswith(stalesweep.APPLIED_HEAD) for t in _card_logs(conn, card)) == 1


def test_option_two_closes_nothing(conn):
    a = _stale(conn)
    _, did = _card(conn)
    _answer(conn, did, stalesweep.OPT_KEEP)
    assert stalesweep.apply_answers() == (0, 0) and tracker.get(conn, a)["state"] == "open"


def test_free_text_numbers_outside_list_are_ignored(conn):
    a, b = _stale(conn), _stale(conn)
    outside = _stale(conn, days=1)
    card, did = _card(conn)
    _answer(conn, did, None, f"#{a} 이랑 #{outside} 닫아")
    assert stalesweep.apply_answers() == (1, 0)
    assert [tracker.get(conn, i)["state"] for i in (a, b, outside)] == ["done", "open", "open"]
    assert any(f"목록 밖 #{outside}" in t for t in _card_logs(conn, card))


def test_attached_file_names_are_not_numbers_to_close(conn):
    """답에 붙인 파일의 이름(「#12 남긴다.txt」)과 첨부 번호는 사람이 적은 번호가 아니다 — 닫지도, 목록 밖이라 적지도 않는다(이슈 #20600)."""
    import decisions
    a, b = _stale(conn), _stale(conn)
    card, did = _card(conn)
    _answer(conn, did, None, f"#{a} 닫아" + decisions.answer_files_suffix([], [(f"#{b} 남긴다.txt", 1000131, "/x/1000131")]))
    assert stalesweep.apply_answers() == (1, 0)
    assert [tracker.get(conn, i)["state"] for i in (a, b)] == ["done", "open"]
    assert not any("목록 밖" in t for t in _card_logs(conn, card))


def test_free_text_reads_only_hash_numbers(conn):
    """「12월 7일」 같은 # 없는 숫자는 번호로 안 읽는다 — 승인 없는 닫힘이 없다. 같은 카드를 두 번 옮겨도 한 번이다."""
    a, b = _stale(conn), _stale(conn)
    card, did = _card(conn)
    _answer(conn, did, None, f"{a}월 {b}일까지 보고 #{b} 만 닫아")
    assert stalesweep.apply_answers() == (1, 0)
    assert [tracker.get(conn, i)["state"] for i in (a, b)] == ["open", "done"]
    assert stalesweep.apply_answers() == (0, 0)
    assert sum(t.startswith(stalesweep.APPLIED_HEAD) for t in _card_logs(conn, card)) == 1
    assert sum(t.startswith(stalesweep.LOG_HEAD) for t in (r["text"] for r in tracker.logs(conn, b))) == 1


def test_error_mid_card_rolls_back_the_whole_card(conn, monkeypatch):
    """카드 한 장 도중 예외면 그 카드의 닫기와 적용 줄을 함께 되돌린다 — 다음 tick 이 처음부터 다시 옮긴다."""
    a, b = _stale(conn), _stale(conn)
    card, did = _card(conn)
    _answer(conn, did, stalesweep.OPT_ALL)
    real, calls = tracker.add_log, []

    def _flaky(c, iid, text, **k):
        if text.startswith(stalesweep.LOG_HEAD) and calls.append(iid) is None and len(calls) == 2:
            raise RuntimeError("둘째 이슈에서 죽는다")
        return real(c, iid, text, **k)
    monkeypatch.setattr(tracker, "add_log", _flaky)
    with pytest.raises(RuntimeError):
        stalesweep.apply_answers()
    assert [tracker.get(conn, i)["state"] for i in (a, b)] == ["open", "open"]
    assert not any(t.startswith(stalesweep.APPLIED_HEAD) for t in _card_logs(conn, card))
    monkeypatch.setattr(tracker, "add_log", real)       # undo() 는 시험 격리(DB 자리)까지 되돌린다 — 이 하나만 되돌린다
    assert stalesweep.apply_answers() == (2, 0)


def test_no_longer_a_target_is_skipped(conn):
    """카드 뒤 지금 손대 대상에서 빠진 이슈 — 「대상 아님」으로 건너뛴다."""
    a = _stale(conn)
    card, did = _card(conn)
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (_ago(-0.01), a))
    conn.commit()
    _answer(conn, did, stalesweep.OPT_ALL)
    assert stalesweep.apply_answers() == (0, 1) and tracker.get(conn, a)["state"] == "open"
    assert any(f"대상 아님 #{a}" in t for t in _card_logs(conn, card))


def test_touched_after_card_is_skipped(conn):
    """아직 묵은 대상이지만 카드를 단 뒤에 손댔다 — 옛 승인으로 닫지 않는다(설계 5.3).
    결정은 9일 전, 손댐은 8일 전이라 대상 재검(7일)은 통과하고 「카드 뒤 손댐」 갈래만 막는다."""
    a = _stale(conn)
    card, did = _card(conn)
    conn.execute("UPDATE issue_decision SET created=? WHERE id=?", (_ago(9), did))
    conn.execute("UPDATE issue SET updated=? WHERE id=?", (_ago(8), a))
    conn.commit()
    assert a in _ids(conn)                                          # 아직 대상이다 — 「대상 아님」 갈래가 아니다
    _answer(conn, did, stalesweep.OPT_ALL)
    assert stalesweep.apply_answers() == (0, 1) and tracker.get(conn, a)["state"] == "open"
    assert any(f"카드 뒤 손댐 #{a}" in t for t in _card_logs(conn, card))
    assert not any("대상 아님" in t for t in _card_logs(conn, card))


def test_card_decision_never_blocks_launches(conn):
    _stale(conn)
    card, did = _card(conn)
    conn.execute("UPDATE issue_decision SET created=?, notified_at=? WHERE id=?", (_ago(1), _ago(1), did))
    conn.commit()
    batch.hold_undecided_issues(emit_fn=SILENT)
    assert not launchgate.block_marked(conn, card)


# ── 두 묶음·셈 줄·보기(설계 덧붙임 specs/2026-12-11-issue-origin-split-design.md 5절) ──────────────────────

def _by(conn, kind, title="세션이 연 것", days=10, session=None, **kw):
    """출처 `kind` 로 만든 묵은 이슈 — `dispose` 등은 `tracker.asker_of` 가 세션이 연 쪽(`auto`)으로 적는다."""
    tracker.set_src(kind, "test_stalesweep", session)
    try:
        iid = tracker.create(conn, title, size="S", **kw)
    finally:
        tracker.clear_src()
    _age(conn, iid, days)
    return iid


def _decision(conn):
    (d,) = tracker.unanswered_decisions(conn, stalesweep.card_issue(conn))
    return tracker.get_decision(conn, d["id"])


def test_card_lists_session_opened_group_first_with_reasons_and_three_options(conn):
    mine = _stale(conn, "사람이 바란 것", days=20)
    work = _stale(conn, "일하던 이슈", days=1)
    auto = _by(conn, "dispose", "등록만 한 것", from_id=work)
    assert tracker.is_auto(tracker.get(conn, auto)) and not tracker.is_auto(tracker.get(conn, mine))
    stalesweep.run(conn, emit=SILENT)
    d = _decision(conn)
    body = d["body"]
    assert body.splitlines()[0].startswith("지난 7일 세션이 연 이슈 1건(등록만 1)")
    assert body.index(f"{stalesweep.AUTO_HEAD} 1건") < body.index(f"#{auto} ") < body.index(f"{stalesweep.ME_HEAD} 1건") \
        < body.index(f"#{mine} ")
    (line,) = [ln for ln in body.splitlines() if ln.startswith(f"#{auto} ")]
    assert line.endswith(f"등록만 · #{work} 에서")
    assert tracker.decision_options(d)[:3] == [stalesweep.OPT_AUTO, stalesweep.OPT_ALL, stalesweep.OPT_KEEP]
    assert stalesweep._listed(body) == [auto, mine] and stalesweep._auto_listed(body) == [auto]


@pytest.mark.parametrize("which", ["auto", "me"])
def test_one_group_only_has_no_session_only_option(conn, which):
    """한 묶음뿐이면 「세션이 연 이슈만」은 「목록 전부」와 같다 — 보기를 둘로 둔다."""
    iid = _by(conn, "dispose") if which == "auto" else _stale(conn)
    stalesweep.run(conn, emit=SILENT)
    d = _decision(conn)
    assert tracker.decision_options(d)[:2] == [stalesweep.OPT_ALL, stalesweep.OPT_KEEP]
    assert stalesweep.OPT_AUTO not in tracker.decision_options(d)
    head = stalesweep.AUTO_HEAD if which == "auto" else stalesweep.ME_HEAD
    assert f"{head} 1건" in d["body"] and stalesweep._listed(d["body"]) == [iid]


def test_session_only_option_closes_only_the_session_opened_group(conn):
    mine, auto = _stale(conn), _by(conn, "dispose")
    card, did = _card(conn)
    _answer(conn, did, stalesweep.OPT_AUTO)
    assert stalesweep.apply_answers() == (1, 0)
    assert tracker.get(conn, auto)["state"] == "done" and tracker.get(conn, mine)["state"] == "open"


def test_session_only_skips_an_issue_moved_to_my_list_meanwhile(conn):
    """카드 뒤 사람이 「내 목록으로」 옮긴 이슈는 「세션이 연 이슈만」으로 닫지 않는다 — 사람 손이 이긴다."""
    _stale(conn)
    a, b = _by(conn, "dispose"), _by(conn, "batch")
    card, did = _card(conn)
    assert tracker.set_asker(conn, a, "me")          # 로그 없이 갈래만 — 「카드 뒤 손댐」·「대상 아님」 갈래가 아니다
    _answer(conn, did, stalesweep.OPT_AUTO)
    assert stalesweep.apply_answers() == (1, 1)
    assert tracker.get(conn, a)["state"] == "open" and tracker.get(conn, b)["state"] == "done"
    assert any(f"내 목록으로 옮김 #{a}" in t for t in _card_logs(conn, card))


def test_all_option_still_closes_both_groups(conn):
    mine, auto = _stale(conn), _by(conn, "dispose")
    _, did = _card(conn)
    _answer(conn, did, stalesweep.OPT_ALL)
    assert stalesweep.apply_answers() == (2, 0)
    assert [tracker.get(conn, i)["state"] for i in (mine, auto)] == ["done", "done"]


def test_old_two_option_card_is_still_applied_by_its_words(conn):
    """바꾸기 전에 단 카드(묶음 머리 없는 본문, 보기 둘)의 답도 글로 읽어 그대로 옮긴다 — 1 은 「목록 전부」다."""
    a, b = _stale(conn), _by(conn, "dispose")
    card = stalesweep.card_issue(conn)
    did = tracker.add_decision(conn, card, title=stalesweep.TITLE, body=f"#{a} 옛 줄 · S\n#{b} 옛 줄 · S\n\n꼬리",
                               options=["목록 전부 닫는다 — 이 목록의 이슈가 절단으로 닫힌다", "현 상태 유지 — 이번 주는 닫지 않는다"])
    _answer(conn, did, 1)
    assert stalesweep.apply_answers() == (2, 0)


def test_status_quo_closes_nothing_on_a_three_option_card(conn):
    mine, auto = _stale(conn), _by(conn, "dispose")
    _, did = _card(conn)
    _answer(conn, did, stalesweep.OPT_KEEP)
    assert stalesweep.apply_answers() == (0, 0)
    assert [tracker.get(conn, i)["state"] for i in (mine, auto)] == ["open", "open"]


def test_why_auto_follows_asker_rules(conn):
    """하위 갈래 — 부모 따라·등록만·이슈 정리자·배치·이슈 조정자·일하던 이슈에서·손으로 옮김."""
    work = _stale(conn, "일하던 이슈", days=1)
    tracker.add_session(conn, work, "t", bg_id="aaaa1111", claude_sid="s1", origin="launch")
    coord = _stale(conn, "조정 이슈", days=1, tags=tracker.COORD_TAG)
    tracker.add_session(conn, coord, "t", bg_id="cccc2222", claude_sid="s2", origin="launch")
    disp = _by(conn, "dispose")
    kid = _by(conn, "child", parent_id=disp)
    rows = {
        "부모 따라": kid,
        "등록만": disp,
        "이슈 정리자": _by(conn, "steward"),
        "배치": _by(conn, "batch"),
        "이슈 조정자": _by(conn, "cli", session="cccc2222"),
        "일하던 이슈에서": _by(conn, "cli", session="aaaa1111", from_id=work),
    }
    moved = _stale(conn, "옮긴 것")
    tracker.set_asker(conn, moved, "auto", line=tracker.ASKER_LINE["auto"])
    rows["손으로 옮김"] = moved
    for want, iid in rows.items():
        row = tracker.get(conn, iid)
        assert tracker.is_auto(row), want
        assert stalesweep.why_auto(conn, row)[0] == want
    assert stalesweep.why_auto(conn, tracker.get(conn, rows["일하던 이슈에서"]))[1] == f"#{work} 에서"
    assert stalesweep.why_auto(conn, tracker.get(conn, kid))[1] == f"#{disp} 후속"


def test_week_line_counts_last_seven_days_and_closed(conn):
    """셈 줄은 만든 날로 지난 7일, 세션이 연 쪽만, 닫힌 것도 센다 — 묵힘과 무관하다."""
    _stale(conn)                                                    # 사람이 바란 것 — 안 센다
    a, b = _by(conn, "dispose", days=0), _by(conn, "batch", days=0)
    old = _by(conn, "dispose", days=0)
    conn.execute("UPDATE issue SET created=? WHERE id=?", (_ago(9), old))
    tracker.update(conn, b, state="done", end_kind="완료")
    conn.commit()
    assert stalesweep.week_line(conn, tracker._now()) == "지난 7일 세션이 연 이슈 2건(등록만 1 · 배치 1) · 그 가운데 닫힘 1"


def test_week_line_with_nothing(conn):
    assert stalesweep.week_line(conn, tracker._now()) == "지난 7일 세션이 연 이슈 0건 · 그 가운데 닫힘 0"
