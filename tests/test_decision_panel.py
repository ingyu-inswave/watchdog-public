"""결정 판 서버 함수(이슈 #2349 Task 4, 설계 #2280 판단 37·38·39·52·53·58·65·76·80·81·82, 문항 28·29, 빈칸 10) —
보기 줄·미리 고름·현 상태 유지 「또는」·자유 글·결정 여럿, 앞 기록 두 줄·첫 주소, 판 줄과 주 단추 첫 글, 밀어 두기 돌아올 곳."""
import json
import re

import pytest

import decision_panel as dp
import decisions
import recheck
import tracker
import ui

SEED = ("[결정 필요] 빌드 확인 화면 시안 승인 — 시안 2회차가 나왔다 — 1) 시안: A 이대로 승인 / B 고칠 곳을 적는다 · "
        "2) 범위 예외: A 이번 판에 넣지 않는다 / B 이번 판에 넣는다 · 기본값(답 없으면): 1) A 2) A")
ISSUE = {"id": 7, "title": "빌드 확인 화면"}


class _Row(dict):
    """sqlite3.Row 처럼 `row["options"]` 가 JSON 글인 행(`tests/test_decide_inline.py` 의 `_Row` 꼴)."""
    def __getitem__(self, k):
        v = dict.__getitem__(self, k)
        return json.dumps(v, ensure_ascii=False) if k == "options" else v


def _row(text, did=11, seq=1, log_id=40, issue_id=7, deferred_at=None):
    p = tracker.parse_decision(text)
    return _Row(id=did, issue_id=issue_id, log_id=log_id, seq=seq, title=p["title"], body=p["body"],
                options=p["options"] + [tracker.STATUS_QUO_LABEL], default_opt=p["default_opt"],
                default_note=p["default_note"], deferred_at=deferred_at)


def _render(rows, **kw):
    kw.setdefault("prior", {})
    return dp.render("T", ISSUE, rows, **kw)


def _go(html):
    return re.search(r'<button type="button" class="dp-go"[^>]*>(.*?)</button>', html)


def test_bundle_radios_prechecked_and_tagged():
    r = _row(SEED)
    assert decisions.parse_bundle(r)["picks"] == [0, 0]            # 씨앗이 묶음으로 읽힌다
    h = _render([r])
    for f in ("b0", "b1"):
        radios = re.findall(rf'<input type="radio" name="d11_{f}"[^>]*>', h)
        assert len(radios) == 2
        assert "checked" in radios[0] and "checked" not in radios[1]
    assert h.count('dp-sug">제안') == 2
    assert not re.search(r"\sid=", h) and " for=" not in h          # `data-iid=`·`data-did=` 는 id 속성이 아니다
    assert h.startswith('<form class="dp" data-dkey="dec-7" data-iid="7"') and 'action="/decisions"' in h
    assert '<input type="hidden" name="back" value="flow">' in h and '<p class="dp-it" data-fr-head>#7 빌드 확인 화면</p>' in h
    assert 'data-kind="bundle"' in h and 'data-sug="0,0"' in h


def test_send_line_and_go_label():
    r = _row(SEED)
    h = _render([r])
    send = re.search(r'<p class="dp-send" data-send>(.*?)</p>', h).group(1)
    assert "<b>이대로 승인</b>" in send and "<b>이번 판에 넣지 않는다</b>" in send
    go = _go(dp.go(7, [r]))
    assert go.group(1) == "제안대로 답하기 (물음 2)" and "disabled" not in go.group(0)


def test_status_quo_moves_to_or_box():
    r = _row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다 · 기본값(답 없으면): 1", did=12)
    h = _render([r])
    assert re.findall(r'<input type="radio" name="d12_opt" value="(\d)"', h) == ["1", "2"]
    orbox = h[h.index('class="dp-q dp-or"'):]
    assert '<legend>또는</legend>' in orbox and 'type="checkbox" name="d12_sq" value="3"' in orbox
    assert "위에서 고른 것 대신 이것만 보낸다" in orbox
    assert 'name="d12_opt" value="3"' not in h
    assert 'data-sug="1"' in h and 'data-sq="3"' in h
    assert _go(dp.go(7, [r])).group(1) == "제안대로 답하기"


def test_no_proposal_locks_go():
    r = _row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다", did=13)
    h = _render([r])
    assert "checked" not in h
    go = _go(dp.go(7, [r]))
    assert "disabled" in go.group(0) and go.group(1) == "물음 1개 중 0개 골랐다"
    assert "고른 보기 없음" in h


def test_free_text_decision():
    r = _row("[결정 필요] 리포트 이름을 무엇으로 할까", did=14)
    h = _render([r])
    assert '<textarea name="d14_text" aria-label="답">' in h and 'data-kind="free"' in h
    go = _go(dp.go(7, [r]))
    assert go.group(1) == "답 보내기" and "disabled" in go.group(0)


DFLT = "[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다 · 기본값(답 없으면): 1"
REC = ("[결정 필요] 알림 간격 — 1) 5분마다 묶는다 — 늦어도 5분이다 (권장, 이어 오는 알림을 덮는다) 2) 30분마다 묶는다 "
       "· 기본값(답 없으면): 없음 — 기다린다")
PLAIN = "[결정 필요] 사진 이름 — 1) 날짜로 짓는다 2) 사람으로 짓는다"
REC_BUNDLE = ("[결정 필요] 옮길 범위 — 1) 원본 크기: A 그대로 (권장) / B 줄인다 · 2) 휴지통: A 옮긴다 / B 두고 간다 (권장) "
              "· 기본값(답 없으면): 없음 — 기다린다")
AT = "2026-12-01T00:00:00"


def _send_of(h):
    return re.search(r'<p class="dp-send" data-send>(.*?)</p>', h).group(1)


def test_two_decisions_start_empty():
    """이슈 #20056 판단 8·32 — 밀어 두지 않은 결정이 둘 이상이면 기본값도 미리 고르지 않는다. 주 단추는 고른 것이 없어 잠긴다."""
    a, b = _row(SEED, did=21, seq=1), _row(DFLT, did=22, seq=2)
    h = _render([a, b])
    assert h.count('<form class="dp"') == 1 and h.count('<fieldset class="dp-d"') == 2
    assert '<legend class="dp-dt">빌드 확인 화면 시안 승인</legend>' in h and '<legend class="dp-dt">화면 꼴</legend>' in h
    assert not re.search(r"<input[^>]* checked", h)
    assert h.count('dp-sug">제안') == 3                              # 표는 그대로 — 묶음 물음 둘과 한 물음 하나
    assert _send_of(h) == "<b>보낼 답 0건</b><br>안 보내는 결정 — 빌드 확인 화면 시안 승인, 화면 꼴"
    go = _go(dp.go(7, [a, b]))
    assert go.group(1) == "답하기 (결정 2 중 0)" and "disabled" in go.group(0)


def test_one_live_and_one_parked_preselects_only_the_live_default():
    """판단 7·8·21 — 밀어 둔 결정은 문턱에 세지 않고 미리 고르지도 않는다."""
    a, b = _row(DFLT, did=22, seq=1), _row(DFLT.replace("화면 꼴", "글자 꼴"), did=23, seq=2, deferred_at=AT)
    h = _render([a, b])
    assert re.findall(r'<input type="radio" name="(d\d+_opt)" value="1"[^>]* checked', h) == ["d22_opt"]
    assert 'data-did="23"' in h and h.count('data-parked="1"') == 1
    assert _send_of(h) == "<b>보낼 답 1건</b><br>화면 꼴: <b>그대로</b><br>안 보내는 결정 — 글자 꼴"
    assert "data-dp-all" not in h                                    # 둘 이상이 아니라 일괄이 없다
    go = _go(dp.go(7, [a, b]))
    assert go.group(1) == "답하기 (결정 2 중 1)" and "disabled" not in go.group(0)


def test_recommendation_is_a_suggestion_but_never_preselected():
    """판단 2·4·8 — 권장만 있는 결정도 「제안」 표와 `data-sug` 를 갖되 하나뿐이어도 미리 고르지 않는다. 「세션 권장」 글은 「제안」이
    대신하고 권하는 이유는 남는다."""
    r = _row(REC, did=31)
    h = _render([r])
    assert 'data-sug="1"' in h and h.count('dp-sug">제안') == 1 and "세션 권장" not in h
    assert "권하는 이유: 이어 오는 알림을 덮는다" in h
    assert not re.search(r"<input[^>]* checked", h) and _send_of(h) == "보낼 답 — 고른 보기 없음"
    go = _go(dp.go(7, [r]))
    assert go.group(1) == "물음 1개 중 0개 골랐다" and "disabled" in go.group(0)
    b = _render([_row(REC_BUNDLE, did=32)])
    assert 'data-sug="0,1"' in b and b.count('dp-sug">제안') == 2 and "세션 권장" not in b
    assert not re.search(r"<input[^>]* checked", b)


def test_recommendation_that_is_not_the_suggestion_keeps_its_faint_mark():
    """문항 3 — 온전하지 않은 묶음(한 물음에만 권장)은 제안이 없는 결정이고 그 권장 보기는 「세션 권장」을 지킨다."""
    r = _row("[결정 필요] 범위 — 1) 크기: A 그대로 (권장) / B 줄인다 · 2) 휴지통: A 옮긴다 / B 두고 간다", did=33)
    h = _render([r])
    assert 'data-sug=""' in h and 'dp-sug">제안' not in h and h.count("세션 권장") == 1


def test_fill_button_counts_what_it_would_fill():
    """판단 14·15·32, 문항 12 — 판 머리의 「제안대로 n건 고르기」는 밀어 두지 않았고 제안이 있는 결정만 센다."""
    rows = [_row(DFLT, did=41, seq=1), _row(REC, did=42, seq=2), _row(PLAIN, did=43, seq=3),
            _row(REC_BUNDLE, did=44, seq=4, deferred_at=AT)]
    h = _render(rows)
    b = re.search(r'<button type="button" class="dp-all" data-dp-all title="([^"]*)">(.*?)</button>', h)
    assert b.group(2) == "제안대로 2건 고르기" and "아직 보내지 않는다" in b.group(1)
    assert h.index("data-fr-head") < h.index("data-dp-all") < h.index('<fieldset class="dp-d"')
    assert "data-dp-all" not in _render([_row(PLAIN, did=43), _row(PLAIN, did=45)])     # 채울 것이 없다
    assert "data-dp-all" not in _render([_row(DFLT, did=41)])                            # 하나면 지금 그대로


def test_status_quo_suggestion_is_tagged_when_not_preselected():
    """문항 2 — 기본값이 현 상태 유지여도 제안이다. 여럿이면 상자를 켜 두지 않으니 표가 그 자리를 말한다."""
    r = _row(PLAIN, did=51)
    r["default_opt"] = 3
    h = _render([r, _row(REC, did=52)])
    box = h[h.index('name="d51_sq"'):h.index('data-did="52"')]
    assert 'dp-sug">제안' in box and " checked" not in box and 'class="dp-q off"' not in h
    assert 'data-sug="3"' in h


def test_model_separates_mark_and_preselect():
    """`prop` 은 표, `pre` 는 미리 고름(판단 8) — `pre` 는 부르는 쪽이 켜고 숫자 기본값일 때만 선다."""
    r = _row(DFLT)
    off, on = dp.model(r), dp.model(r, pre=True)
    assert off["has_prop"] and not off["has_pre"] and on["has_pre"]
    assert [o["prop"] for o in off["qs"][0]["opts"]] == [True, False] and not any(o["pre"] for o in off["qs"][0]["opts"])
    assert [o["pre"] for o in on["qs"][0]["opts"]] == [True, False]
    rec = dp.model(_row(REC), pre=True)
    assert rec["has_prop"] and not rec["has_pre"] and not any(o["pre"] for o in rec["qs"][0]["opts"])


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    c = tracker.connect()
    yield c
    c.close()


def test_prior_lines_skip_machine_lines(conn):
    """계획 글은 「`[인계 잠금] x`·`요약 둘째`·`[머지 훅] y`·`요약 첫째` 순으로 쓰면 [첫째, 둘째]」였다 — 그 차례로 쓰면 오래된 것
    먼저가 [둘째, 첫째] 라 API 계약(오래된 것 먼저)과 어긋난다. 결정에서 거슬러 읽는 차례로 적은 목록으로 보고 쓰는 차례를 뒤집었다."""
    iid = tracker.create(conn, "결정 이슈", size="S")
    for t in ("요약 첫째", "[머지 훅] y", "요약 둘째", "[인계 잠금] x"):
        tracker.add_log(conn, iid, t)
    lid = tracker.add_log(conn, iid, f"{tracker.DECISION_PREFIX} 고를 것 — 1) 가 2) 나")
    got = dp.prior_lines(conn, {"issue_id": iid, "log_id": lid})
    assert [t for _hm, t in got] == ["요약 첫째", "요약 둘째"]
    assert all(re.fullmatch(r"\d\d:\d\d", hm) for hm, _t in got)
    assert dp.prior_lines(conn, {"issue_id": iid, "log_id": None}) == []


def test_first_url_and_open_line():
    assert dp.first_url(["검토 페이지 https://h/x.html 를 본다"]) == ("페이지", "https://h/x.html")
    assert dp.first_url(["https://h.example/a."]) == ("h.example", "https://h.example/a")
    assert dp.first_url(["주소 없음"]) is None
    r = _row("[결정 필요] 시안 확인 — 검토 페이지 https://h/x.html 를 본다 — 1) 승인 2) 고친다 · 기본값(답 없으면): 1", did=15)
    h = _render([r])
    assert "페이지 열기 — 새 탭" in h and 'href="https://h/x.html" target="_blank" rel="noopener"' in h
    assert 'href="/issues/7#log40"' in h and "결정 앞 기록 전부 보기 — 이슈 기록" in h
    plain = _render([_row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다", did=16)])
    assert "새 탭" not in plain and "결정 앞 기록 전부 보기" in plain


def test_prior_lines_are_drawn_in_panel():
    r = _row(SEED)
    h = _render([r], prior={11: [("09:10", "요약 <첫째>"), ("09:12", "요약 둘째")]})
    assert '<p class="dp-l"><span class="num">09:10</span> 요약 &lt;첫째&gt;</p>' in h


def test_session_word():
    assert dp.session_word(True, True, 0) == "세션이 답을 기다린다"
    assert dp.session_word(False, True, 0) == "답하면 세션이 이어 뜬다"
    assert dp.session_word(False, False, 0) == "답은 다음 회차가 읽는다"


def test_session_word_knows_parked_decisions():
    """이슈 #20056 판단 35 — 이어 발사는 밀어 둔 결정까지 답해야 뜬다. 산 세션이나 꺼진 스위치는 밀어 둔 것과 상관없다."""
    assert dp.session_word(False, True, 1) == "밀어 둔 1건도 답해야 이어 뜬다"
    assert dp.session_word(True, True, 1) == "세션이 답을 기다린다"
    assert dp.session_word(False, False, 1) == "답은 다음 회차가 읽는다"


def test_parked_left_counts_only_beside_live_decisions():
    live, parked = _row(DFLT), _row(DFLT, did=12, deferred_at=AT)
    assert dp.parked_left([live]) == 0 and dp.parked_left([live, parked]) == 1 and dp.parked_left([live], outside=2) == 2
    assert dp.parked_left([parked]) == 0                             # 밀어 둔 것이 마지막 열린 결정이면 답하면 뜬다
    done = _row(DFLT, did=13, deferred_at=AT)
    dict.__setitem__(done, "state", "answered")
    assert dp.parked_left([live, done]) == 0                         # 답한 결정은 세지 않는다


def test_render_word_counts_parked_beside_live():
    """판 폼의 세션 낱말(`data-word`)은 판에 함께 실린 밀어 둔 결정도 센다."""
    r = _row(SEED)
    assert 'data-word="밀어 둔 1건도 답해야 이어 뜬다"' in _render([r, _row(SEED, did=12, deferred_at=AT)], wait_tag=True)


def _open(rows):
    for r in rows:
        dict.__setitem__(r, "state", "open")
    return rows


def test_talk_card_head_knows_parked_decisions():
    """대화 카드도 같은 낱말이다(판단 35) — 장 끝 줄에 서고, 아무것도 안 고른 하나짜리는 접기 줄에 선다(이슈 #20562)."""
    h = dp.talk_card("T", ISSUE, _open([_row(DFLT, did=61, seq=1), _row(DFLT, did=63, seq=2, deferred_at=AT)]), wait_tag=True)
    assert '<span class="dc-w num">남은 2건 · 밀어 둔 1건도 답해야 이어 뜬다</span>' in h
    h = dp.talk_card("T", ISSUE, _open([_row(REC, did=61, seq=1), _row(DFLT, did=63, seq=2, deferred_at=AT)]), wait_tag=True)
    assert re.search(r'data-dc-say role="status"><span class="msr"[^>]*>priority_high</span><span class="num">남은 2건 · 밀어 둔 1건도 답해야', h)


def test_talk_card_many_starts_empty_with_one_line_head():
    """이슈 #20056 판단 2·4·8·11·15·34 — 여럿이면 기본값도 미리 고르지 않고, 권장만 있는 보기도 「제안」이고, 머리는 한 줄이며 장에는 둥근
    보내기 대신 「다음」과 고른 수 줄이 선다. 밀어 둔 결정은 건수에 없다."""
    h = dp.talk_card("T", ISSUE, _open([_row(DFLT, did=60, seq=1, deferred_at=AT), _row(DFLT, did=61, seq=2), _row(REC, did=62, seq=3)]))
    assert " checked" not in h and h.count('<span class="dc-tag">제안</span>') == 3 and "세션 권장" not in h
    assert '<div class="dc-head"><div class="dc-pg">' in h and ">제안대로 2건 고르기</button></div></div>" in h
    assert h.count("data-dc-fold") == 2 and h.index("data-dc-sum") < h.index("data-dc-fold") < h.index('class="dc-row"')   # 접기는 입력 줄 바로 위
    assert "2건 중 0건 골랐다" in h and re.search(r"data-dc-go [^>]*hidden>", h) and re.search(r"data-dc-step [^>]*(?<!hidden)>다음<", h)
    assert 'aria-label="결정 카드 — 남은 3건"' in h
    arts = re.findall(r"<article [^>]*>", h)
    assert [" hidden" in a for a in arts] == [True, False, True]        # 밀어 두지 않은 첫 결정에서 시작한다
    assert ['data-dflt="1"' in a for a in arts] == [True, True, False]


def test_talk_card_single_bundle_with_recommendations_offers_fill():
    """판단 22 — 하나뿐인 묶음 결정은 「제안대로 고르기」. 기본값이 있으면 지금처럼 미리 골라 두니 단추가 없고, 단추도 넘길 장도 없으면
    머리 줄이 서지 않는다(이슈 #20562 판단 5)."""
    h = dp.talk_card("T", ISSUE, _open([_row(REC_BUNDLE, did=64)]))
    assert ">제안대로 고르기</button>" in h and '<div class="dc-head">' in h and " checked" not in h
    assert '<div class="dc-pg">' in h and re.search(r'data-dc-pg="1"[^>]* hidden>', h)      # 넘길 것은 없다
    h = dp.talk_card("T", ISSUE, _open([_row(DFLT, did=65)]))
    assert ">제안대로 " not in h and h.count(" checked") == 1 and '<div class="dc-head" hidden>' in h
    assert '<span class="dc-l">보낼 답</span><span class="dc-a">' in h and f'placeholder="{dp.CARD_HINT_MORE}"' in h   # 미리 골랐으니 나갈 답이 선다


def test_talk_card_puts_a_single_link_after_the_goal():
    """이슈 #20562 판단 7 — 볼 것이 하나면 목적 글 끝에 잇고(`in`), 둘 이상이면 다음 줄이다. 사이에 빈칸이 있어야 글자가 링크에 안 붙는다."""
    t = "[결정 필요] 승인 — 목적: 폰으로 다 본다 — 볼 것: {} — 배경 한 줄이다 — 1) 가 2) 나 · 기본값(답 없으면): 없음 — 기다린다"
    h = dp.talk_card("T", ISSUE, _open([_row(t.format("설계서 /issues/1/report/2"), did=70)]))
    assert '<div class="dc-ctx in"><p class="dgoal">' in h and '</p> <ul class="dsee"' in h
    h = dp.talk_card("T", ISSUE, _open([_row(t.format("설계서 /issues/1/report/2, 시안 /issues/1/report/3"), did=71)]))
    assert '<div class="dc-ctx"><p class="dgoal">' in h and h.count("<li><a") == 2


def test_talk_card_marks_a_repeated_goal_line():
    """판단 34 — 목적 줄이 바로 앞 장과 같으면 표식을 달아 여럿일 때 되풀이하지 않는다(CSS). 앞 장이 답한 장이면 목적 줄이 거기 없으니 남긴다."""
    goal = "[결정 필요] {} — 목적: 폰으로 다 본다 — 배경 한 줄이다 — 1) 가 2) 나 · 기본값(답 없으면): 1"
    rows = _open([_row(goal.format("첫째"), did=66, seq=1), _row(goal.format("둘째"), did=67, seq=2), _row(DFLT, did=68, seq=3)])
    h = dp.talk_card("T", ISSUE, rows)
    assert h.count('class="dgoal"') == 2
    assert ["data-samegoal" in a for a in re.findall(r"<article [^>]*>", h)] == [False, True, False]
    dict.__setitem__(rows[0], "state", "answered")
    assert "data-samegoal" not in dp.talk_card("T", ISSUE, rows)
    assert ".dc.many [data-samegoal] .dgoal{display:none}" in ui.TALK_CSS


def test_only_a_parked_decision_left_is_still_a_single_one():
    """열린 것이 밀어 둔 결정 하나뿐이면 그것이 하나짜리다 — 기본값을 지금처럼 미리 고른다."""
    assert [m["has_pre"] for m in dp.models([_row(DFLT, deferred_at=AT)])] == [True]
    assert [m["has_pre"] for m in dp.models([_row(DFLT, deferred_at=AT), _row(DFLT, did=12)])] == [False, True]
    assert [m["has_pre"] for m in dp.models([_row(DFLT, deferred_at=AT), _row(DFLT, did=12, deferred_at=AT)])] == [False, False]


def test_deferred_panel_offers_raise():
    r = _row(SEED, deferred_at="2026-12-01T00:00:00")
    a = dp.lines("T", 7, [r], deferred=True)
    assert 'name="on" value="0"' in a and "되올리기" in a and 'name="on" value="1"' not in a
    assert 'action="/decisions/11/defer"' in a and '<input type="hidden" name="back" value="flow">' in a
    assert 'href="/decisions?d=11"' in a and 'href="/issues/7"' in a
    assert "밀어 둔 결정 — 답하지 않으면" in _render([r], deferred=True)
    live = dp.lines("T", 7, [_row(SEED)])
    assert 'name="on" value="1"' in live and "밀어 두기" in live


def test_handle_defer_honours_back(conn):
    iid = tracker.create(conn, "밀어 둘 이슈", size="S")
    did = tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가", "나"])
    assert decisions.handle_defer(did, {"on": ["1"], "back": ["now"]}) == (200, "", "/issues")   # 옛 「지금」 돌아올 곳은 이슈다(#20145 판 2)
    code, _msg, loc = decisions.handle_defer(did, {"on": ["0"]})
    assert code == 200 and loc.startswith(f"/decisions?d={did}")


def test_status_quo_proposal_is_prechecked():
    """리뷰 I1 — 제안이 「현 상태 유지」면 그 상자를 미리 켜고(라디오는 아무것도 안 고른다), 주 단추는 「현 상태 유지로 답하기」
    (decpanel.js `label` 과 같은 글), 「보낼 답」은 현 상태 유지 머리를 굵게 싣는다. 다른 물음은 흐린다(`off`)."""
    r = _row("[결정 필요] 화면 꼴 — 1) 그대로 2) 바꾼다", did=15)
    r["default_opt"] = 3                                             # 3 = 덧붙은 현 상태 유지
    assert decisions.decision_model(r)["proposal"]["opt"] == 3
    h = _render([r])
    assert not re.search(r'<input type="radio"[^>]*checked', h)
    assert re.search(r'<input type="checkbox" name="d15_sq" value="3"[^>]*checked', h)
    assert 'data-sug="3"' in h and 'data-sq="3"' in h
    assert 'class="dp-q off"' in h
    sq_head = decisions.split_label(tracker.STATUS_QUO_LABEL)["head"]
    send = re.search(r'<p class="dp-send" data-send>(.*?)</p>', h).group(1)
    assert send == f"보낼 답 — <b>{sq_head}</b>"
    go = _go(dp.go(7, [r]))
    assert go.group(1) == "현 상태 유지로 답하기" and "disabled" not in go.group(0)


# ── 다시 챙길 날이 걸린 이슈의 결정(이슈 #20147 규칙 다) ─────────────────────────────────────

RC_ISSUE = {**ISSUE, "archived_until": "2026-12-16", "wait_since": "2026-12-01", "wait_note": "제품 담당 확인"}
RC_NOTE = "답해도 세션은 안 뜬다. 다시 챙길 날 12-16(수)이 걸려 있다. 이으려면 날짜를 지우고 띄운다"


def test_answer_note_stands_before_the_send_line_on_the_list_panel():
    assert recheck.ANSWER_NOTE_FMT.format(day="12-16(수)") == RC_NOTE
    h = dp.render("T", RC_ISSUE, [_row(DFLT)], prior={}, back="flow")
    assert RC_NOTE in h and h.index(RC_NOTE) < h.index('<p class="dp-send"')
    assert RC_NOTE not in dp.render("T", RC_ISSUE, [_row(DFLT)], prior={}, back="flow", live=True)  # 산 세션이 받는다
    assert RC_NOTE not in dp.render("T", {**ISSUE, "archived_until": "2026-12-16"}, [_row(DFLT)], prior={}, back="flow")


def test_answer_note_stands_above_the_talk_card_send():
    h = dp.talk_card("T", RC_ISSUE, _open([_row(DFLT, did=61)]))
    assert RC_NOTE in h and h.index(RC_NOTE) < h.index('<div class="dc-ans">')
    assert RC_NOTE not in dp.talk_card("T", RC_ISSUE, _open([_row(DFLT, did=61)]), live=True)
    assert RC_NOTE not in dp.talk_card("T", ISSUE, _open([_row(DFLT, did=61)]))


def test_answer_note_words():
    assert recheck.answer_note(RC_ISSUE, False) == RC_NOTE
    assert recheck.answer_note(RC_ISSUE, True) == ""
    assert recheck.answer_note(ISSUE, False) == ""
    assert recheck.DECISION_SKIP == "[결정 재개 안 함] 다시 챙길 날이 걸려 있다 — 사람이 띄운다"


def test_wipe_button_uses_clear_all_not_restart_alt():
    """이슈 #20279 판 2 어긋남 26 — 「비우기」는 `clear_all`, `restart_alt`(다시 띄우기 몫)가 아니다(3-1)."""
    h = dp.talk_card("T", ISSUE, _open([_row(DFLT, did=61, seq=1), _row(DFLT, did=63, seq=2)]))
    m = re.search(r'<button type="button" data-dc-wipe hidden>(.*?)</button>', h)
    assert m and ">clear_all<" in m.group(1) and "restart_alt" not in m.group(1)
