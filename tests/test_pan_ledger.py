"""판 장부 순수 층(이슈 #1779 판 1, Task 1) — 장부 읽기·상태 줄 문법·한 줄 쓰기."""
import pytest

import pan_ledger as pl
import issues

LEDGER = """머리 글
<!-- 이정표:시작 -->
## 판 장부
크기: L
판수: 3

### 판 1/3 — 판 장부와 닫기 문지기
크기: M
상태: 끝남 52811040e8

### 판 2/3 — 같은 이슈 이어 가기
크기: M
상태: 진행

### 판 3/3 – 매일 점검
크기: M
<!-- 이정표:끝 -->
꼬리 글
"""


def test_markers_match_issues_constants():
    assert (pl.BEGIN, pl.END) == (issues.MILESTONE_BEGIN, issues.MILESTONE_END)


def test_parse_reads_pans_and_status():
    pans = pl.parse_ledger(LEDGER)
    assert [(p.k, p.n, p.title, p.size, p.state) for p in pans] == [
        (1, 3, "판 장부와 닫기 문지기", "M", "끝남"),
        (2, 3, "같은 이슈 이어 가기", "M", "진행"),
        (3, 3, "매일 점검", "M", "")]
    assert pans[0].sha == "52811040e8"


def test_markers_inside_fence_are_not_a_ledger():
    fenced = "```\n" + LEDGER + "```\n"
    assert pl.parse_ledger(fenced) is None
    assert len(pl.parse_ledger(fenced + LEDGER)) == 3     # 펜스 뒤 진짜 장부는 읽는다


def test_unreadable_status_is_question_mark():
    for bad in ("끝났음", "기다림 언젠가 — x", "기다림 2026-13-40 — x", "기다림 2026-12-09", "끝남 xyz", "안 함 1779"):
        assert pl.parse_status(bad)["state"] == "?", bad


def test_status_grammar_is_tolerant():
    assert pl.parse_status("기다림 2026-12-09 – 한 달 오탐 집계")["cond"] == "한 달 오탐 집계"
    assert pl.parse_status("안함 1779.5")["addr"] == "1779.5"
    assert pl.parse_status("끝남   52811040e8")["sha"] == "52811040e8"


def test_set_status_touches_only_that_line():
    out = pl.set_status(LEDGER, 3, "진행")
    assert out.replace("크기: M\n상태: 진행\n<!-- 이정표:끝 -->", "크기: M\n<!-- 이정표:끝 -->") == LEDGER
    assert pl.set_status(LEDGER, 2, None).count("상태:") == 1


def test_one_pan_block_is_a_ledger():
    body = "<!-- 이정표:시작 -->\n## 판 장부\n### 판 1/1 — 하나뿐\n크기: S\n<!-- 이정표:끝 -->\n"
    pans = pl.parse_ledger(body)
    assert len(pans) == 1 and pans[0].title == "하나뿐" and pans[0].size == "S"


def test_block_without_pan_heads_is_not_a_ledger():
    once = "<!-- 이정표:시작 -->\n## 판 짜기(자동 산출)\n\n크기: M\n판수: 1\n한 판으로 끝난다.\n<!-- 이정표:끝 -->\n"
    assert pl.parse_ledger(once) is None


def test_indented_markers_are_not_a_ledger():
    indented = "\n".join("    " + ln if ln else ln for ln in LEDGER.split("\n"))
    assert pl.parse_ledger(indented) is None


def test_second_status_line_is_ignored():
    body = LEDGER.replace("상태: 진행\n", "상태: 진행\n상태: 끝남 abcdef0\n")
    p2 = pl.parse_ledger(body)[1]
    assert (p2.state, p2.sha, p2.raw) == ("진행", "", "진행")


def test_set_status_unknown_pan_raises():
    with pytest.raises(KeyError):
        pl.set_status(LEDGER, 9, "진행")
    with pytest.raises(ValueError):
        pl.set_status("장부 없는 본문\n", 1, "진행")


def test_carry_status_keeps_existing_lines_by_number():
    old = pl.set_status(LEDGER, 3, "안 함 1779.5")
    new = ("## 판 장부\n"
           "### 판 1/2 — 판 장부\n크기: M\n\n"
           "### 판 2/2 — 이어 가기\n크기: S\n상태: 기다림 2026-12-09 — 한 달 집계\n")
    out, moved = pl.carry_status(old, new)
    assert moved == 1
    assert "### 판 1/2 — 판 장부\n크기: M\n상태: 끝남 52811040e8\n" in out
    assert "상태: 진행" not in out              # 새 글의 상태 줄이 이긴다
    assert "안 함" not in out                    # 새 글에서 빠진 판 3 의 상태는 버린다
    assert out.replace("상태: 끝남 52811040e8\n", "", 1) == new


def test_prompt_block_empty_without_ledger():
    assert pl.prompt_block("장부 없는 본문", 1779) == ""


def test_prompt_block_names_current_pan_and_commands():
    text = pl.prompt_block(LEDGER, 1779)
    assert text.startswith("## 판 장부 — 이 이슈는 트랙 하나다\n")
    assert "- 판 1/3 「판 장부와 닫기 문지기」 — 끝남 52811040e8\n" in text
    assert "- 판 3/3 「매일 점검」 — 손대지 않음\n" in text
    assert "지금 할 판: 판 2." in text
    assert "`{wd_bin}/issue-pan 1779 <판> 진행`" in text
    assert "`{wd_bin}/merge-request 1779 <브랜치> --green \"…\" --pan <판>`" in text


def test_prompt_block_without_current_pan_says_close():
    done = pl.set_status(pl.set_status(LEDGER, 2, "끝남 abcdef0"), 3, "안 함 1779.5")
    assert "지금 할 판: 없음 — 결과 리포트를 쓰고 닫는다." in pl.prompt_block(done, 1779)


def test_wait_due_includes_past_and_today():
    def wait(k, d):
        return pl.Pan(k=k, n=3, title="", state="기다림", date=d, cond="x")
    pans = [wait(1, "2026-11-14"), wait(2, "2026-11-15"), wait(3, "2026-11-16"),
            pl.Pan(k=4, n=4, title="", state="진행")]
    assert [p.k for p in pl.wait_due(pans, "2026-11-15")] == [1, 2]


def test_format_status_round_trips():
    for state, kw in (("진행", {}), ("기다림", {"date": "2026-12-09", "cond": "집계"}),
                      ("끝남", {"sha": "52811040e8"}), ("안 함", {"addr": "1779.5"})):
        v = pl.format_status(state, **kw)
        assert pl.parse_status(v)["state"] == state, v
    assert pl.format_status("끝남", sha="52811040e8") == "끝남 52811040e8"
    with pytest.raises(ValueError):
        pl.format_status("끝남", sha="xyz")


def test_current_and_unfinished_and_describe():
    pans = pl.parse_ledger(LEDGER)
    assert [p.k for p in pl.unfinished(pans)] == [2, 3]
    assert pl.current(pans).k == 2
    assert pl.current(pl.parse_ledger(pl.set_status(LEDGER, 2, None))).k == 2
    assert [pl.describe(p) for p in pans] == ["끝남 52811040e8", "진행", "손대지 않음"]
    bad = pl.parse_ledger(pl.set_status(LEDGER, 3, "끝났음"))[2]
    assert (bad.state, pl.describe(bad)) == ("?", "못 읽는 상태 줄: 끝났음")


# ── 읽기 경계(리뷰 뒤 보강) ─────────────────────────────────────────────

def test_tilde_fence_hides_a_ledger():
    assert pl.parse_ledger("~~~\n" + LEDGER + "~~~\n") is None


def test_status_line_inside_fence_in_block_is_ignored():
    body = LEDGER.replace("크기: M\n상태: 진행\n", "```\n상태: 끝남 abcdef0\n```\n크기: M\n")
    p2 = pl.parse_ledger(body)[1]
    assert (p2.state, p2.size) == ("", "M")
    out = pl.set_status(body, 2, "진행")       # 펜스 속 줄은 그대로 두고 펜스 밖 크기 줄 뒤에 넣는다
    assert "```\n상태: 끝남 abcdef0\n```\n크기: M\n상태: 진행\n" in out


def test_plan_head_inside_fence_is_not_a_pan():
    body = LEDGER.replace("### 판 3/3 – 매일 점검\n", "```\n### 판 9/9 — 예시\n```\n### 판 3/3 – 매일 점검\n")
    assert [p.k for p in pl.parse_ledger(body)] == [1, 2, 3]


def test_short_or_info_closing_fence_does_not_close():
    # 연 것보다 짧은 닫이, 정보 문자열이 붙은 닫이는 펜스를 닫지 않는다 — 뒤 장부도 펜스 안이다
    for opener, closer in (("````\n", "```\n"), ("```\n", "```python\n")):
        assert pl.parse_ledger(opener + LEDGER + closer + LEDGER) is None, (opener, closer)
    assert len(pl.parse_ledger("````\n" + LEDGER + "`````\n" + LEDGER)) == 3   # 긴 닫이는 닫는다


def test_unclosed_fence_hides_everything_after():
    assert pl.parse_ledger("머리\n```\n" + LEDGER + LEDGER) is None


def test_crlf_body_reads_and_writes_keep_crlf():
    crlf = LEDGER.replace("\n", "\r\n")
    pans = pl.parse_ledger(crlf)
    assert [(p.k, p.state, p.size, p.raw) for p in pans] == [
        (1, "끝남", "M", "끝남 52811040e8"), (2, "진행", "M", "진행"), (3, "", "M", "")]
    out = pl.set_status(crlf, 3, "진행")
    assert out.replace("크기: M\r\n상태: 진행\r\n<!-- 이정표:끝 -->", "크기: M\r\n<!-- 이정표:끝 -->") == crlf
    out2 = pl.set_status(crlf, 2, "끝남 abcdef0")
    assert out2 == crlf.replace("상태: 진행\r\n", "상태: 끝남 abcdef0\r\n")


def test_set_status_without_size_line_inserts_after_head():
    body = "<!-- 이정표:시작 -->\n### 판 1/1 — 하나\n본문 줄\n<!-- 이정표:끝 -->\n"
    assert pl.set_status(body, 1, "진행") == body.replace("### 판 1/1 — 하나\n", "### 판 1/1 — 하나\n상태: 진행\n")


def test_prompt_block_with_only_waiting_or_unreadable_pans_left():
    rest = pl.set_status(pl.set_status(LEDGER, 2, "기다림 2026-12-09 — 집계"), 3, "끝났음")
    text = pl.prompt_block(rest, 1779)
    assert "지금 할 판: 없음 — 남은 판은 기다림이거나 못 읽는 상태 줄이다." in text and "결과 리포트를 쓰고 닫는다" not in text


def test_control_char_in_status_reads_as_unreadable():
    """읽기와 쓰기가 같은 문법이어야 한다 — `format_status` 가 못 쓰는 값은 `parse_status` 도 못 읽는다(\\r 하나·NUL)."""
    for bad in ("기다림 2999-01-01 — a\rb", "기다림 2999-01-01 — a\x00b", "기다림 2999-01-01 — a\x1bb"):
        assert pl.parse_status(bad)["state"] == "?", repr(bad)
    body = LEDGER.replace("크기: M\n<!-- 이정표:끝 -->", "크기: M\n상태: 기다림 2999-01-01 — a\rb\n<!-- 이정표:끝 -->")
    assert pl.parse_ledger(body)[2].state == "?"
    assert "못 읽는 상태 줄" in pl.prompt_block(body, 1)      # describe 가 터지지 않는다
    assert pl.parse_status("기다림 2999-01-01 — 탭\t조건")["state"] == "기다림"   # 탭은 공백으로 둔다


# ---- 기다림 줄의 시각(이슈 #20485 3-2) ------------------------------------------

def test_wait_status_reads_time():
    st = pl.parse_status("기다림 2026-12-18 18:30 — 재기")
    assert (st["state"], st["date"], st["hm"], st["cond"]) == ("기다림", "2026-12-18", "18:30", "재기")
    st = pl.parse_status("기다림 2026-12-18 — 18:30 회의")        # 조건 안의 시각 글은 조건이다
    assert (st["hm"], st["cond"]) == ("", "18:30 회의")
    assert pl.parse_status("기다림 2026-12-18 25:00 — x")["state"] == "?"


def test_format_status_time_round_trips():
    assert pl.format_status("기다림", date="2026-12-18", cond="c", hm="08:00") == "기다림 2026-12-18 — c"
    v = pl.format_status("기다림", date="2026-12-18", cond="c", hm="18:30")
    assert v == "기다림 2026-12-18 18:30 — c"
    st = pl.parse_status(v)
    assert pl.format_status(st["state"], date=st["date"], cond=st["cond"], hm=st["hm"]) == v


def test_pan_when_is_wake_key():
    assert pl.Pan(k=1, n=1, title="", state="기다림", date="2026-12-18").when == "2026-12-18"
    assert pl.Pan(k=1, n=1, title="", state="기다림", date="2026-12-18", hm="18:30").when == "2026-12-18 18:30"


def test_wait_due_by_minute():
    p = pl.Pan(k=1, n=1, title="", state="기다림", date="2026-12-18", hm="18:30", cond="x")
    q = pl.Pan(k=2, n=2, title="", state="기다림", date="2026-12-18", cond="x")        # 시각 없는 줄 = 08:00
    assert [x.k for x in pl.wait_due([p, q], "2026-12-18T18:29:59")] == [2]
    assert [x.k for x in pl.wait_due([p, q], "2026-12-18T18:30:00")] == [1, 2]
    assert [x.k for x in pl.wait_due([p, q], "2026-12-18T07:59:59")] == []
    assert [x.k for x in pl.wait_due([p, q], "2026-12-18")] == [1, 2]        # 옛 부름 — 그날 안 모두


def _ledger_conn(conn, s2):
    import tracker
    body = LEDGER.replace("### 판 3/3 – 매일 점검\n크기: M\n", f"### 판 3/3 – 매일 점검\n크기: M\n{s2}\n")
    return tracker.create(conn, "트랙", size="L", body=body)


def test_wake_note_date_key_skips_timed_line(conn):
    import tracker
    iid = tracker.create(conn, "트랙", size="L", body=LEDGER)
    tracker.add_log(conn, iid, "[판 깨움] 판 2 2026-12-18 18:30 — launched")
    assert pl.wake_note(conn, iid, 2, "2026-12-18") is None
    assert pl.wake_note(conn, iid, 2, "2026-12-18 18:30") == "launched"
    tracker.add_log(conn, iid, "[판 깨움] 판 2 2026-12-18 — blocked: x")
    assert pl.wake_note(conn, iid, 2, "2026-12-18") == "blocked: x"
    assert pl.wake_note(conn, iid, 2, "2026-12-18 18:30") == "launched"


@pytest.fixture
def at_0930(monkeypatch):
    import datetime
    import tracker
    today = datetime.date.today().isoformat()
    monkeypatch.setattr(tracker, "_now", lambda: f"{today}T09:30:00")
    monkeypatch.setattr(tracker, "today_str", lambda: today)
    return today


def test_apply_refuses_past_time_but_keeps_cond_edit(conn, at_0930):
    today = at_0930
    iid = _ledger_conn(conn, f"상태: 기다림 {today} — 옛 조건")      # 시각 없는 줄 = 08:00, 이미 지났다
    code, said = pl.apply(conn, iid, 3, f"기다림 {today} 09:00 — x")
    assert code == 409 and "지났다" in said
    code, said = pl.apply(conn, iid, 3, f"기다림 {today} — 새 조건")      # 때 그대로 조건만 고친다
    assert code == 200, said
    code, said = pl.apply(conn, iid, 3, f"기다림 {today} 18:30 — 새 조건")
    assert code == 200 and "기다림 " + today + " 18:30 — 새 조건" in said
