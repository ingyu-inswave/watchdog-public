"""결정 화면(이슈 #1498 B 갈래) — 주소 링크·함께 남긴 글·배경 있는 묶음.

정본은 `specs/2026-11-05-decision-card-1498-design.md` §5.2~§5.4 다."""
import pytest

import tracker
import ui


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


# --- §5.2 주소를 링크로 ------------------------------------------------------------------

def _a(url_html):
    return f'<a href="{url_html}" target="_blank" rel="noopener">{url_html}</a>'


@pytest.mark.parametrize("raw,want", [
    ("리포트 https://x.example/r/1 를 보라", "리포트 " + _a("https://x.example/r/1") + " 를 보라"),
    ("끝 구두점 http://x.example/a.", "끝 구두점 " + _a("http://x.example/a") + "."),
    ("쉼표 https://x.example/a, 다음", "쉼표 " + _a("https://x.example/a") + ", 다음"),
    ("여럿 https://x.example/a;: 끝", "여럿 " + _a("https://x.example/a") + ";: 끝"),
    ("낫표 「https://x.example/a」 안", "낫표 「" + _a("https://x.example/a") + "」 안"),
    ("괄호(https://x.example/a) 밖", "괄호(" + _a("https://x.example/a") + ") 밖"),
])
def test_esc_links_trims_trailing_and_parens(raw, want):
    assert ui.esc_links(raw) == want


def test_esc_links_escapes_first():
    """esc 가 먼저다 — 주소 안 `&` 는 `&amp;`, 주소 밖 꺾쇠도 글자로 남는다."""
    got = ui.esc_links('<b>x</b> https://x.example/q?a=1&b=2 "끝"')
    assert got == ("&lt;b&gt;x&lt;/b&gt; " + _a("https://x.example/q?a=1&amp;b=2") + " &quot;끝&quot;")


@pytest.mark.parametrize("raw", [
    "javascript:alert(1)", "ftp://x.example/a", "data:text/html,<b>", "https:// 빈 주소", "",
])
def test_esc_links_only_http_schemes(raw):
    assert "<a " not in ui.esc_links(raw)
    assert ui.esc_links(raw) == ui.esc(raw)


def test_esc_links_none_is_empty():
    assert ui.esc_links(None) == ""


def _add_decision(conn, iid, text, *, src=None):
    """로그 한 줄 + 결정 개체 — 세션이 `bin/issue-log` 로 올린 꼴은 src 로 출처를 준다."""
    import issues
    lid = tracker.add_log(conn, iid, text, src=src)
    issues.decision_from_log(conn, iid, lid, text)
    return tracker.decisions(conn, iid)[-1]


def _no_link_in_summary_or_button(h):
    import re
    for tag in ("summary", "button"):
        for inner in re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}>", h, re.S):
            assert "<a " not in inner, f"<{tag}> 안에 링크: {inner[:80]}"


_URL = "https://192.0.2.10:8097/code/claude/x/blob/a.md"


def test_proposal_background_link_in_expanded_paragraph(conn):
    """제안이 있는 결정 — 배경 더 보기를 펼친 자리에 링크 실은 `.bgfull`, summary 의 clamp 는 글자만."""
    import issues
    iid = tracker.create(conn, "링크 시험", size="S")
    d = _add_decision(conn, iid, f"{tracker.DECISION_PREFIX} 리포트 자리 — 문서는 {_URL} 에 있다 — "
                                 "1) evidence 아래 — 증거판이 찾는다 2) docs 아래 — 매뉴얼에 실린다 · 기본값(답 없으면): 1 · 증거판")
    h = issues.decision_card("tok", iid, "/issues")
    bgd = h[h.index('<details class="bgd">'):]
    bgd = bgd[:bgd.index("</details>")]
    summary = bgd[:bgd.index("</summary>")]
    assert '<span class="clamp">' in summary and "<a " not in summary
    assert f'<p class="bgfull">문서는 <a href="{_URL}" target="_blank" rel="noopener">{_URL}</a> 에 있다</p>' in bgd
    _no_link_in_summary_or_button(h)
    assert d["id"]


def test_direct_background_why_and_source_links(conn):
    """직접 답할 결정 — 배경 전문·근거 보기·세션이 남긴 원문에 링크, summary·button 안엔 없다."""
    import issues
    iid = tracker.create(conn, "링크 시험 둘", size="S")
    _add_decision(conn, iid, f"{tracker.DECISION_PREFIX} 눈 승인 — 시안은 {_URL} 에 있다 — "
                             f"1) 승인한다 — 시안 근거는 {_URL} 2) 고친다 — 다시 묻는다 · 기본값(답 없으면): 없음 — 기다린다")
    h = issues.decision_card("tok", iid, "/issues")
    link = f'<a href="{_URL}" target="_blank" rel="noopener">{_URL}</a>'
    assert f'<span class="lbl2">배경</span> 시안은 {link} 에 있다</p>' in h
    why = h[h.index('<details class="why">'):]
    assert link in why[:why.index("</details>")]
    src = h[h.index('<details class="srcd">'):]
    assert link in src[:src.index("</details>")]
    _no_link_in_summary_or_button(h)


def test_css_hides_clamp_when_background_open():
    assert ".dz .bgd[open] .clamp{display:none}" in ui.CSS


# --- §5.3 결정과 함께 남긴 요약 줄 ----------------------------------------------------------

_S = "sessaaaa"
_LOG = ("cli", "issue-log", _S)
_DEC = (f"{tracker.DECISION_PREFIX} 설계 승인 — 무엇을 만드는지는 위 줄에 남겼다 — "
        "1) 승인 — 계획으로 간다 (권장, 코드 대조 반영) 2) 고친다 — 다시 묻는다 · 기본값(답 없으면): 없음 — 기다린다")


def _log(conn, iid, text, src=_LOG, at=None):
    lid = tracker.add_log(conn, iid, text, src=src)
    if at:
        conn.execute("UPDATE issue_log SET at=? WHERE id=?", (at, lid))
        conn.commit()
    return lid


def _dec(conn, iid, src=_LOG, at=None, text=_DEC):
    import issues
    lid = _log(conn, iid, text, src=src, at=at)
    issues.decision_from_log(conn, iid, lid, text)
    return next(r for r in tracker.decisions(conn, iid) if r["log_id"] == lid)


def _ctx(conn, row):
    import decisions as dmod
    return dmod.context_lines(conn, [row]).get(row["id"], [])


def test_context_same_session_run_in_order(conn):
    iid = tracker.create(conn, "요약 줄", size="S")
    _log(conn, iid, "만들 것 — 하나", at="2026-11-05T10:00:00")
    _log(conn, iid, "안 할 것 — 둘", at="2026-11-05T10:00:05")
    row = _dec(conn, iid, at="2026-11-05T10:00:09")
    assert _ctx(conn, row) == ["만들 것 — 하나", "안 할 것 — 둘"]


def test_context_stops_at_other_session_or_human(conn):
    iid = tracker.create(conn, "끼어듦", size="S")
    _log(conn, iid, "더 앞 줄", at="2026-11-05T10:00:00")
    _log(conn, iid, "다른 세션 줄", src=("cli", "issue-log", "sessbbbb"), at="2026-11-05T10:00:01")
    _log(conn, iid, "바로 앞 줄", at="2026-11-05T10:00:02")
    row = _dec(conn, iid, at="2026-11-05T10:00:03")
    assert _ctx(conn, row) == ["바로 앞 줄"]
    iid2 = tracker.create(conn, "사람 끼어듦", size="S")
    _log(conn, iid2, "더 앞 줄", at="2026-11-05T10:00:00")
    _log(conn, iid2, "사람이 친 줄", src=("web", "POST /issues/1/log", ""), at="2026-11-05T10:00:01")
    _log(conn, iid2, "바로 앞 줄", at="2026-11-05T10:00:02")
    row2 = _dec(conn, iid2, at="2026-11-05T10:00:03")
    assert _ctx(conn, row2) == ["바로 앞 줄"]


def test_context_stops_at_other_decision(conn):
    iid = tracker.create(conn, "앞 결정", size="S")
    _log(conn, iid, "앞 결정의 요약", at="2026-11-05T10:00:00")
    _dec(conn, iid, at="2026-11-05T10:00:01")
    _log(conn, iid, "뒤 결정의 요약", at="2026-11-05T10:00:02")
    row = _dec(conn, iid, at="2026-11-05T10:00:03")
    assert _ctx(conn, row) == ["뒤 결정의 요약"]


def test_context_stops_at_ten_minute_gap(conn):
    iid = tracker.create(conn, "간격", size="S")
    _log(conn, iid, "11분 앞", at="2026-11-05T09:48:00")
    _log(conn, iid, "1분 앞", at="2026-11-05T09:59:01")
    _log(conn, iid, "바로 앞", at="2026-11-05T10:00:00")
    row = _dec(conn, iid, at="2026-11-05T10:00:01")
    assert _ctx(conn, row) == ["1분 앞", "바로 앞"]
    # 간격은 바로 뒤에 담은 줄과 잰다 — 결정 줄과 10분 넘게 떨어져도 사슬이 이어지면 담는다
    iid2 = tracker.create(conn, "사슬", size="S")
    ats = ["2026-11-05T09:40:00", "2026-11-05T09:49:00", "2026-11-05T09:58:00"]
    for i, at in enumerate(ats):
        _log(conn, iid2, f"줄 {i}", at=at)
    row2 = _dec(conn, iid2, at="2026-11-05T10:00:00")
    assert _ctx(conn, row2) == ["줄 0", "줄 1", "줄 2"]


def test_context_skips_same_session_marker_lines(conn):
    iid = tracker.create(conn, "표식", size="S")
    _log(conn, iid, "요약 하나", at="2026-11-05T10:00:00")
    _log(conn, iid, "[합격선] 이번 판 경계 기록", src=("cli", "issue-scope", _S), at="2026-11-05T10:00:01")
    _log(conn, iid, "요약 둘", at="2026-11-05T10:00:02")
    row = _dec(conn, iid, at="2026-11-05T10:00:03")
    _log(conn, iid, "[결정 재개 표식] 세션이 켰다", src=("cli", "issue-wait-decision", _S), at="2026-11-05T10:00:04")
    _log(conn, iid, "결정 뒤 줄은 안 담는다", at="2026-11-05T10:00:05")
    assert _ctx(conn, row) == ["요약 하나", "요약 둘"]


def test_context_empty_without_session(conn):
    iid = tracker.create(conn, "세션 없음", size="S")
    _log(conn, iid, "같은 빈 세션 줄", src=("cli", "issue-log", ""), at="2026-11-05T10:00:00")
    row = _dec(conn, iid, src=("cli", "issue-log", ""), at="2026-11-05T10:00:01")
    assert _ctx(conn, row) == []
    import decisions as dmod
    assert dmod.context_lines(conn, []) == {}


def test_context_caps_at_twelve(conn):
    iid = tracker.create(conn, "상한", size="S")
    for i in range(15):
        _log(conn, iid, f"줄 {i:02d}", at=f"2026-11-05T10:00:{i:02d}")
    row = _dec(conn, iid, at="2026-11-05T10:00:30")
    got = _ctx(conn, row)
    assert got == [f"줄 {i:02d}" for i in range(3, 15)]


def _ctx_block(h):
    i = h.index('<details class="ctx"')
    return h[i:h.index("</details>", i) + len("</details>")]


_NODEF = (f"{tracker.DECISION_PREFIX} 눈 승인 — 시안을 보고 고른다 — "
          "1) 승인 — 그대로 간다 (권장, 시안 확인) 2) 고친다 — 다시 묻는다 · 기본값(답 없으면): 없음 — 기다린다")
_NOREC = _NODEF.replace(" (권장, 시안 확인)", "")
_WITHDEF = (f"{tracker.DECISION_PREFIX} 리포트 자리 — 증거판이 읽을 자리를 정한다 — "
            "1) evidence 아래 — 증거판이 찾는다 2) docs 아래 — 매뉴얼에 실린다 · 기본값(답 없으면): 1 · 증거판")


@pytest.mark.parametrize("text,before,after", [
    (_NOREC, 'class="dec-h"', 'class="why-out"'),              # 직접 답할 결정 — 머리 바로 아래, 이유 줄·배경보다 앞
    (_NODEF, 'class="quick"', 'class="totalk"'),               # 글 권장만 있는 결정 — 제안 줄 아래, 「다르게 고르기」 밖(#20056)
])
def test_context_renders_open_without_default_on_both_screens(conn, text, before, after):
    import decisions as dmod
    import issues
    iid = tracker.create(conn, "그리기", size="S")
    _log(conn, iid, f"요약 — 문서 {_URL}", at="2026-11-05T10:00:00")
    _log(conn, iid, "안 할 것 — <b>둘</b>", at="2026-11-05T10:00:01")
    row = _dec(conn, iid, at="2026-11-05T10:00:02", text=text)
    # 결정 화면 열림 보기는 목록만이라(이슈 #2403 판단 1) 답 폼이 서는 「전체」 보기에서 잰다
    for h in (issues.decision_card("tok", iid, "/issues"), dmod.render_page("tok", {"f": ["all"]})):
        part = h.split(f'id="d{row["id"]}"', 1)[1]
        blk = _ctx_block(part)
        assert blk.startswith('<details class="ctx" open><summary>세션이 함께 남긴 글 2줄</summary>')
        assert f'<li>요약 — 문서 <a href="{_URL}" target="_blank" rel="noopener">{_URL}</a></li>' in blk
        assert "<li>안 할 것 — &lt;b&gt;둘&lt;/b&gt;</li>" in blk
        ctx = part.index('<details class="ctx"')
        assert part.index(before) < ctx < part.index(after) and ctx < part.index('class="bgfull"')
        assert 'class="more"' not in part[:part.index('class="bgfull"')]


def test_context_renders_inside_more_after_background_for_proposal(conn):
    import decisions as dmod
    import issues
    iid = tracker.create(conn, "그리기 둘", size="S")
    _log(conn, iid, "요약 하나", at="2026-11-05T10:00:00")
    row = _dec(conn, iid, at="2026-11-05T10:00:01", text=_WITHDEF)
    # 결정 화면 열림 보기는 목록만이라(이슈 #2403 판단 1) 답 폼이 서는 「전체」 보기에서 잰다
    for h in (issues.decision_card("tok", iid, "/issues"), dmod.render_page("tok", {"f": ["all"]})):
        part = h.split(f'id="d{row["id"]}"', 1)[1]
        more = part[part.index('<details class="more">'):]
        blk = _ctx_block(more)
        assert blk.startswith('<details class="ctx"><summary>세션이 함께 남긴 글 1줄</summary>')
        assert more.index('<details class="bgd">') < more.index('<details class="ctx"') < more.index('class="chs"')


def test_context_block_absent_when_no_lines(conn):
    import issues
    iid = tracker.create(conn, "0줄", size="S")
    _dec(conn, iid, src=("web", "POST /issues/1/log", ""), text=_NODEF)
    assert 'class="ctx"' not in issues.decision_card("tok", iid, "/issues")


def test_decision_area_without_context_still_renders(conn):
    """옛 호출부(인자 없음)는 그대로 돈다 — 접이 없이."""
    import decisions as dmod
    iid = tracker.create(conn, "옛 호출", size="S")
    _log(conn, iid, "요약 하나", at="2026-11-05T10:00:00")
    _dec(conn, iid, at="2026-11-05T10:00:01", text=_NODEF)
    rows = tracker.decisions(conn, iid, state="open")
    h = dmod.decision_area("tok", iid, rows, on=False)
    assert 'class="ctx"' not in h and "제안이 있는 결정 1" in h


# --- §5.4 묶음 블록 — 배경 있는 승인 묶음 ------------------------------------------------------

# 승인 결정 #1498(결정 1581) 원문을 §2.2 꼴로 배경을 넣어 다시 쓴 판
_APPROVAL_BG = (
    f"{tracker.DECISION_PREFIX} 결정 카드 설계 승인 — 지난 열흘 세션이 올린 결정 172건 중 171건이 배경·보기별 결과·"
    "제안 이유 중 하나가 빠졌다. 이 설계가 승인돼야 계획·구현으로 간다(요약 줄을 위에 남겼다)"
    " — 1) 승인: 이대로 승인 — 계획(또는 구현)으로 넘어간다 (권장) / 고칠 곳을 적는다 — 덧붙일 글대로 고치고 다시 묻는다"
    " · 2) 승인 꼴: 묶음 한 건 — 지금 이 결정처럼 한 번 눌러 승인한다 (권장) / 갈림길마다 결정 — 갈림길을 하나씩 답하고"
    " 마지막에 승인한다"
    " · 3) 이유 의무: 모든 결정 — 숫자 기본값에도 이유를 써야 올라간다 (권장) / 눈 승인만 — 숫자 기본값은 번호만 달아도"
    " 올라간다"
    " · 4) 전문가가 정한 갈림길: 권장 하나 의무 — 전문가 몫 갈림길도 미리 골라 둔다 (권장) / 권장 없이 허용 — 그 물음은"
    " 사람이 직접 골라야 답이 나간다"
    " · 5) 요약 줄 범위: 결정 앞 줄만 — 결정 뒤에 붙인 원문 주소 줄은 안 보인다 (권장) / 결정 뒤 10분 줄도 — 읽는 사이"
    " 줄이 늘 수 있다"
    " · 6) 화면 부품: 문서대로 짓는다 — 묶음 라디오·접이를 다시 써 바로 짓는다 (권장) / ui-ux-expert 에게 먼저 — 시안"
    " 한 회차가 더 든다"
    " · 기본값(답 없으면): 없음 — 기다린다")
# 실제로 올라온 원문(로그 17640) — 배경이 없다
_APPROVAL_OLD = (
    f"{tracker.DECISION_PREFIX} 결정 카드 설계 승인 — 1) 승인: 이대로 승인 — 계획을 쓰고 구현으로 넘어간다 (권장)"
    " / 고칠 곳을 적는다 — 아래 「선택지 밖 답」에 적으면 고치고 다시 묻는다"
    " · 2) 승인 꼴: 묶음 한 건 — 지금 이 결정처럼 한 번 눌러 승인한다 (권장) / 갈림길마다 결정 — 갈림길을 하나씩 답하고"
    " 마지막에 승인한다 · 기본값(답 없으면): 없음 — 기다린다")
_LABELS = ["승인", "승인 꼴", "이유 의무", "전문가가 정한 갈림길", "요약 줄 범위", "화면 부품"]


def test_bundle_with_background_parses(conn):
    import decisions as dmod
    iid = tracker.create(conn, "승인 묶음", size="S")
    row = _dec(conn, iid, text=_APPROVAL_BG)
    b = dmod.parse_bundle(row)
    assert b is not None and [s["label"] for s in b["subs"]] == _LABELS
    assert all(len(s["opts"]) == 2 and s["opts"][0]["rec"] and not s["opts"][1]["rec"] for s in b["subs"])
    assert b["subs"][0]["opts"][0]["text"] == "이대로 승인 — 계획(또는 구현)으로 넘어간다"
    assert b["pre"].startswith("지난 열흘 세션이 올린 결정 172건") and b["pre"].endswith("(요약 줄을 위에 남겼다)")
    assert b["picks"] is None
    m = dmod.decision_model(row)
    assert m["proposal"] is None and m["pre"] == b["pre"]
    assert (m["suggest"]["kind"], m["suggest"]["picks"], m["suggest"]["src"]) == ("bundle", [0] * 6, "rec")


def test_bundle_without_background_unchanged(conn):
    """배경 없는 옛 묶음 — pre 는 빈 글이고 물음은 지금과 같다."""
    import decisions as dmod
    iid = tracker.create(conn, "옛 승인 묶음", size="S")
    row = _dec(conn, iid, text=_APPROVAL_OLD)
    b = dmod.parse_bundle(row)
    assert b["pre"] == "" and [s["label"] for s in b["subs"]] == ["승인", "승인 꼴"]
    assert dmod.decision_model(row)["pre"] == ""


def test_background_bundle_card_preselects_and_explains(conn):
    import issues
    iid = tracker.create(conn, "승인 묶음 그리기", size="S")
    _log(conn, iid, "만들 것 — 거절과 묶음", at="2026-11-05T10:00:00")
    row = _dec(conn, iid, text=_APPROVAL_BG, at="2026-11-05T10:00:01")
    h = issues.decision_card("tok", iid, "/issues")
    r = h.split(f'id="d{row["id"]}"', 1)[1]
    assert r.count('role="radiogroup"') == 6
    for i in range(6):
        assert f'<input type="radio" name="b{i}" value="0" checked required>' in r
    assert "승인 보내기</button>" in r and "why-out" not in r       # 승인 카드는 갈림길을 접고 보내기 이름이 나갈 것을 말한다(#20794)
    # 배경은 문장마다 한 줄이다(이슈 #2373) — 두 문장이라 목록으로 선다
    assert ('<div class="bgfull"><span class="lbl2">배경</span> <ul class="bgl">'
            '<li>지난 열흘 세션이 올린 결정 172건') in r
    assert '<input type="text" name="note" placeholder="덧붙일 글"' in r
    assert "세션이 함께 남긴 글 1줄" in r


def test_bundle_answer_appends_note(conn, monkeypatch):
    import batch
    import decisions as dmod
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    iid = tracker.create(conn, "덧붙일 글", size="S")
    row = _dec(conn, iid, text=_APPROVAL_BG)
    form = {f"b{i}": ["0"] for i in range(6)}
    form["b0"] = ["1"]
    code, _b, _l = dmod.handle_answer(row["id"], dict(form, note=["  3절 거절 문구를 고친다 "]))
    assert code == 200
    ans = tracker.get_decision(conn, row["id"])["answer"]
    assert ans.startswith("1) 승인: 고칠 곳을 적는다 — 덧붙일 글대로 고치고 다시 묻는다 · 2) 승인 꼴: 묶음 한 건")
    assert ans.endswith("6) 화면 부품: 문서대로 짓는다 — 묶음 라디오·접이를 다시 써 바로 짓는다 — 3절 거절 문구를 고친다")
    # 빈 덧붙일 글은 아무것도 잇지 않는다
    row2 = _dec(conn, iid, text=_APPROVAL_BG)
    code, _b, _l = dmod.handle_answer(row2["id"], dict({f"b{i}": ["0"] for i in range(6)}, note=["  "]))
    assert code == 200
    assert tracker.get_decision(conn, row2["id"])["answer"].endswith("묶음 라디오·접이를 다시 써 바로 짓는다")


def test_esc_links_stops_at_backtick():
    """리뷰 반영 — 「함께 남긴 글」의 `` `https://…` `` 꼴에서 백틱이 주소에 붙어 404 링크가 됐다."""
    out = ui.esc_links("보라 `https://x.example/docs` 끝")
    assert 'href="https://x.example/docs"' in out
