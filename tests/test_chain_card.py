"""이슈 #1947 Task 4 — 이슈 상세 계보 카드의 사슬 상태 줄(`issue_rel.render(..., state=)`, spec 5.5).

카드는 `chain_state.build` 결과 dict 만 읽는다 — 시험은 dict 를 손으로 짓는다(DB 는 상세 화면 시험에만 쓴다).
CLI(`chain_cli.format_chain`)와 같은 말(why·막힌 줄·다시·인계)을 내는지도 함께 잰다."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chain_cli  # noqa: E402
import chain_state  # noqa: E402
import issue_rel  # noqa: E402
import issues  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402

BROKEN_WHY = "자동 발사가 막힌 뒤 아무도 안 띄움"
MISS = "[결정 재개 실패] launch-blocked: 프리플라이트 실패 — 경로 없음"
RESTART = "막힌 원인부터 복구 → 관제소에서 띄우기 (issue-launch 1653)"


def _mk(conn, title, parent_id=None, **kw):
    iid = tracker.create(conn, title, parent_id=parent_id, size=kw.pop("size", "M"), **kw)
    assert iid is not None
    return iid


def _member(iid, title, state="open", role="", cur=False, outside=False, depth=0):
    return {"id": iid, "title": title, "state": state, "depth": depth, "role": role,
            "cur": cur, "outside": outside, "end": ""}


def _open(iid, title, role, kind="idle", why="대기", **kw):
    d = {"id": iid, "title": title, "state": "open", "role": role, "kind": kind,
         "word": chain_state.KIND_WORD[kind], "why": why, "miss": "", "restart": "", "handoff": "",
         "next": [], "at": ""}
    d.update(kw)
    return d


# ---------------------------------------------------------------- state=None 은 종전 그대로


def test_card_unchanged_without_state():
    conn = tracker.connect()
    a = _mk(conn, "뿌리 이슈")
    b = _mk(conn, "후속", parent_id=a)
    chain = [dict(tracker.get(conn, a), _depth=0), dict(tracker.get(conn, b), _depth=1)]
    row = tracker.get(conn, b)
    conn.close()
    plain = issue_rel.render("tok", row, "/issues", chain=chain)
    assert issue_rel.render("tok", row, "/issues", chain=chain, state=None) == plain
    assert 'class="chain-state"' not in plain
    assert not any(f">{w}</span>" in plain for w in ("시작", "꼬리", "판 밖"))


# ---------------------------------------------------------------- 상태 줄


def test_card_shows_broken_tail_line():
    a, b = _pair()
    st = _state_for(a, b)
    st["open"][0]["at"] = "2026-11-11T11:01:00"
    html = _render(a, b, st)
    block = _block(html)
    assert f"꼬리 #{b}" not in block and "끊김" in block      # 열린 구성원이 이 쪽 하나 — 이름을 뺀다(#1964 판단 16)
    assert BROKEN_WHY in block
    assert '<span class="cs-k">기록 원문</span>' in block and "launch-blocked" in block
    assert '<span class="cs-k">다시</span> 막힌 원인부터 복구 → 관제소에서 띄우기</p>' in block
    assert 'title="터미널: issue-launch 1653"' in block   # 터미널 명령은 title 로(판단 14)
    assert "(11-11 11:01)" in block                       # CLI 와 같은 시각 꼴
    assert '<span class="pill bad"><span class="msr" aria-hidden="true">warning</span> 끊김</span>' in block   # 판단 21
    assert ":" not in re.sub(r"<[^>]+>", "", block).replace("11:01", "").split("launch-blocked")[0]   # 콜론 라벨 없음(판단 15)
    # 상태 줄은 카드 머리 바로 아래, 행 목록 위
    assert html.index("card-title") < html.index('class="chain-state"') < html.index('<div class="rows">')


def _block(html):
    """상태 블록(`div.chain-state`)만 — 구성원 줄 앞까지."""
    start = html.index('class="chain-state"')
    end = html.find('<div class="rows">', start)
    return html[start:end if end > 0 else html.find("</section>", start)]


def _row(iid):
    conn = tracker.connect()
    try:
        return tracker.get(conn, iid)
    finally:
        conn.close()


def _chain(a, b):
    conn = tracker.connect()
    try:
        return [dict(tracker.get(conn, a), _depth=0), dict(tracker.get(conn, b), _depth=1)]
    finally:
        conn.close()


def _pair(conn=None):
    c = tracker.connect()
    try:
        a = _mk(c, "뿌리 이슈")
        b = _mk(c, "후속", parent_id=a)
    finally:
        c.close()
    return a, b


def _state_for(a, b, *, kind="broken", role_b="tail", **over):
    st = {"root": {"id": a, "title": "뿌리 이슈", "state": "done"},
          "members": [_member(a, "뿌리 이슈", state="done", role="root"),
                      _member(b, "후속", role=role_b, cur=True, depth=1)],
          "open": [_open(b, "후속", role_b, kind=kind, why=BROKEN_WHY if kind == "broken" else "대기",
                         miss=MISS if kind == "broken" else "", restart=RESTART if kind == "broken" else "")],
          "done": False, "live_unknown": False}
    st.update(over)
    return st


def _rows(html):
    """행(`.row`) 조각들 — 행 머리 `<div class="row">`·`<div class="row d1">` 로만 쪼갠다(row-main 등은 안 쪼갠다)."""
    return re.split(r'<div class="row(?: d\d)?">', html)[1:]


def _has(row_html, word):
    """행에 역할 표지 알약(`ui.pill` 이 낸 그대로의 마크업)이 있는가 — 제목에 낱말이 들어 있어도 속지 않게 마크업으로 잰다."""
    return f'<span class="pill idle">{word}</span>' in row_html


def _render(a, b, st):
    return issue_rel.render("tok", _row(b), "/issues", chain=_chain(a, b), state=st)


def test_card_role_pills():
    a, b = _pair()
    conn = tracker.connect()
    c = _mk(conn, "바깥 일", parent_id=b)
    conn.close()
    st = _state_for(a, b, role_b="mid")
    st["members"].append(_member(c, "바깥 일", role="tail", outside=True, depth=2))
    st["open"].append(_open(c, "바깥 일", "tail"))
    st["open"].sort(key=lambda o: (o["role"] != "tail", o["id"]))
    conn = tracker.connect()
    chain = _chain(a, b) + [dict(tracker.get(conn, c), _depth=2)]
    conn.close()
    html = issue_rel.render("tok", _row(b), "/issues", chain=chain, state=st)
    rows = _rows(html)
    by = {i: next(r for r in rows if f"#{i} " in r) for i in (a, b, c)}
    assert _has(by[a], "시작") and not _has(by[a], "꼬리") and not _has(by[a], "판 밖")
    assert not any(_has(by[b], w) for w in ("시작", "꼬리", "판 밖"))   # 열린 시작이 아닌 중간 행에는 표지 없음
    assert _has(by[c], "꼬리") and _has(by[c], "판 밖") and not _has(by[c], "시작")


def test_card_marks_open_root_as_start_not_by_role():
    """열린 뿌리 이슈는 자식이 열려 있으면 role 이 mid 지만 그래도 시작이다(root id 로 가른다)."""
    a, b = _pair()
    st = {"root": {"id": a, "title": "뿌리 이슈", "state": "open"},
          "members": [_member(a, "뿌리 이슈", role="mid"), _member(b, "후속", role="tail", cur=True, depth=1)],
          "open": [_open(b, "후속", "tail"), _open(a, "뿌리 이슈", "mid")],
          "done": False, "live_unknown": False}
    html = _render(a, b, st)
    row_a = next(r for r in _rows(html) if f"#{a} " in r)
    assert _has(row_a, "시작") and not _has(row_a, "꼬리")


def test_card_single_issue_still_shows_state_line():
    conn = tracker.connect()
    a = _mk(conn, "단독")
    row = tracker.get(conn, a)
    conn.close()
    st = {"root": {"id": a, "title": "단독", "state": "open"},
          "members": [_member(a, "단독", role="tail", cur=True)],
          "open": [_open(a, "단독", "tail", kind="broken", why=BROKEN_WHY, miss=MISS, restart=RESTART)],
          "done": False, "live_unknown": False}
    html = issue_rel.render("tok", row, "/issues", chain=[row], state=st)
    assert '<div class="rows">' not in html           # 1건이면 목록은 여전히 없다
    assert 'class="chain-state"' in html and "끊김" in html and '<span class="cs-k">다시</span>' in html
    assert f"#{a}" not in _block(html)                 # 이 쪽 하나뿐 — 같은 번호를 두 번 말하지 않는다(판단 16)


def test_own_line_folds_what_the_head_line_already_says():
    """이 쪽 이슈는 알약과 까닭 한 줄만 보이고 기록 원문·다시·띄우기 자리는 접이 안이다(이슈 #20018 판단 39). 남의 줄은 그대로 편 채다."""
    conn = tracker.connect()
    a = _mk(conn, "뿌리")
    b = _mk(conn, "후속", parent_id=a)
    tracker.add_session(conn, b, "s", "", "a0000001")
    conn.close()
    block = _block(issues.render_issue_detail("TOK", b)[1])
    fold = block[block.index('<details class="cs-more" data-fresh-ok>'):block.index("</details>")]
    assert f'href="/issues/{a}#lineage"' in block and block.count("cs-more") == 1
    assert 'class="cs-act"' in fold and 'class="cs-head"' not in fold and 'class="cs-k">다시</span>' in fold
    assert "details.cs-more" in str(ui.LINEAGE_JS)                # `#lineage` 로 오면 편다


def test_card_shows_every_open_line_tails_first():
    a, b = _pair()
    st = _state_for(a, b, kind="idle", role_b="mid")
    st["members"].append(_member(9001, "꼬리", role="tail", depth=2))
    st["open"] = [_open(9001, "꼬리", "tail", kind="ask", why="결정 1건 답 기다림"),
                  _open(b, "후속", "mid", kind="idle", why="대기")]
    html = _render(a, b, st)
    assert html.index("꼬리 #9001") < html.index(f"중간 #{b}")
    assert "결정 기다림" in html and "대기" in html
    assert '<a class="cs-who" href="/issues/9001#lineage">꼬리 #9001</a>' in html   # 현재 이슈가 아니면 그 쪽 계보(판단 17)
    assert f'<b class="cs-who">중간 #{b}</b>' in html                                # 이 쪽 이슈는 굵게


def test_card_ask_pill_class_and_idle_pill_class():
    a, b = _pair()
    st = _state_for(a, b, kind="idle", role_b="mid")
    st["members"].append(_member(9001, "꼬리", role="tail", depth=2))
    st["open"] = [_open(9001, "꼬리", "tail", kind="ask", why="결정 1건"), _open(b, "후속", "mid")]
    html = _render(a, b, st)
    line = html[html.index('class="chain-state"'):html.index('<div class="rows">')]
    assert '<span class="pill idle">대기</span>' in line
    assert 'pill warn">결정 기다림' in line            # 상세가 「답 대기」에 쓰는 warn(timeline.py)


def test_card_no_line_when_chain_done():
    a, b = _pair()
    st = _state_for(a, b)
    st.update(open=[], done=True)
    assert 'class="chain-state"' not in _render(a, b, st)


def test_card_handoff_is_a_link_not_a_path():
    """판단 19 — 날 경로 글은 없고 「HANDOFF.md」 낱말이 HANDOFF 화면 링크다. 다시 줄이 비면 「인계 HANDOFF.md」 한 줄."""
    a, b = _pair()
    st = _state_for(a, b, kind="idle")
    st["open"][0]["handoff"] = "/tmp/wt/HANDOFF.md"
    html = _render(a, b, st)
    assert "/tmp/wt" not in html
    assert (f'<p class="cs-sub"><span class="cs-k">인계</span> <a href="/issues/{b}/handoff">HANDOFF.md</a></p>'
            in html)
    assert html.count("/handoff") == 1


def test_card_handoff_head_of_restart_is_the_only_link():
    """다시 줄이 HANDOFF 머리로 시작하면 그 낱말이 링크이고 인계 줄은 없다(판단 19)."""
    a, b = _pair()
    st = _state_for(a, b)
    st["open"][0].update(handoff="/tmp/wt/HANDOFF.md", restart=chain_state.HANDOFF_READ + RESTART)
    html = _render(a, b, st)
    assert "/tmp/wt" not in html and html.count(f'href="/issues/{b}/handoff"') == 1
    assert (f'<span class="cs-k">다시</span> <a href="/issues/{b}/handoff">HANDOFF.md</a> 부터 읽기 → '
            '막힌 원인부터 복구 → 관제소에서 띄우기</p>') in html
    assert '<span class="cs-k">인계</span>' not in html


def test_card_live_unknown_never_says_broken_and_shows_why_as_is():
    a, b = _pair()
    st = _state_for(a, b, kind="idle")
    st["open"][0]["why"] = "대기 (세션 확인 불가)"
    st["live_unknown"] = True
    html = _render(a, b, st)
    assert ">끊김</span>" not in html and "대기 (세션 확인 불가)" in html   # 알약은 없다(안내 줄 글에는 낱말이 든다)


def test_card_live_unknown_adds_cli_unknown_line():
    a, b = _pair()
    st = _state_for(a, b, kind="idle")
    assert chain_state.UNKNOWN_LINE not in _render(a, b, st)
    st["live_unknown"] = True
    html = _render(a, b, st)
    assert (f'<p class="cs-sub cs-unknown">{chain_state.UNKNOWN_LINE} · '
            '<a href="/issues/') in html and re.search(rf'href="/issues/{b}\?again=\d+#lineage">다시 받기</a></p>', html)          # 다음 할 일 하나(판단 24)
    assert chain_state.UNKNOWN_LINE in chain_cli.format_chain(st)       # CLI 와 같은 글
    assert "data-frag" not in html                                      # 세션을 모르면 띄우기 자리도 없다(판단 8)


def test_card_matches_cli_text():
    """카드와 CLI 가 같은 why·막힌 줄·다시를 낸다(spec 3) — 카드는 다시 줄 끝 터미널 괄호만 title 로 옮긴다(#1964 판단 14)."""
    a, b = _pair()
    st = _state_for(a, b)
    html = _render(a, b, st)
    cli = chain_cli.format_chain(st)
    for piece in (BROKEN_WHY, MISS, RESTART):
        assert piece in cli
    for piece in (BROKEN_WHY, MISS, issues.CHAIN_CLI_TAIL.sub("", RESTART)):
        assert piece in html


def _card_lines(html, label):
    """카드의 보조 줄(`cs-sub`) 가운데 라벨이 `label` 인 것의 보이는 글(태그를 걷고 이스케이프를 푼다) 목록."""
    import html as _h
    found = re.findall(r'<p class="cs-sub"[^>]*><span class="cs-k">%s</span> (.*?)</p>' % label, html)
    return [_h.unescape(re.sub(r"<[^>]+>", "", m)) for m in found]


_CARD_LABEL = {"막힌 줄": "기록 원문", "다시": "다시"}


def _cli_lines(text, label):
    return [ln.split(f"{label}: ", 1)[1] for ln in text.splitlines() if ln.strip().startswith(f"{label}: ")]


_KIND_CASES = {          # 갈래 → (kind, miss, restart) — restart 는 `restart_text` 가 내는 말 그대로
    "broken": ("broken", MISS, RESTART),
    "archived-with-miss": ("archived", MISS, "보관 해제 뒤 다시 고르기"),
    "idle-with-session": ("idle", "", "다음 회차 띄우기 (issue-launch 9)"),
    "idle-no-session": ("idle", "", "첫 회차 띄우기 (issue-launch 9)"),
    "ask": ("ask", "", "결정에 답하기"),
    "dep": ("dep", "", "선행 #7 끝내기"),
    "run": ("run", "", ""),                  # 사람이 할 일 없는 갈래 — 두 줄 다 없다(CLI 도 안 싣는다)
}


import pytest  # noqa: E402


@pytest.mark.parametrize("case", sorted(_KIND_CASES))
def test_card_matches_cli_for_every_kind(case):
    """막힌 줄·다시 는 갈래와 무관하게 CLI 와 같은 조건·같은 글이다(승인된 합격선: 다시 시작할 지점은 CLI 와 카드가 같다)."""
    kind, miss, restart = _KIND_CASES[case]
    a, b = _pair()
    st = _state_for(a, b, kind="idle")
    st["open"][0].update(kind=kind, word=chain_state.KIND_WORD[kind], why="까닭 한 줄", miss=miss, restart=restart)
    html, cli = _render(a, b, st), chain_cli.format_chain(st)
    for label, want in (("막힌 줄", miss), ("다시", restart)):
        c = _card_lines(html, _CARD_LABEL[label])
        k = [issues.CHAIN_CLI_TAIL.sub("", x) for x in _cli_lines(cli, label)]
        assert c == k, (case, label, c, k)                 # 있고 없음도 같다(글은 터미널 괄호만 다르다)
        assert c == ([issues.CHAIN_CLI_TAIL.sub("", want)] if want else [])
    assert not re.search(r"issue-(?:launch|close)", re.sub(r'title="[^"]*"', "", html))   # 판단 14


def test_card_escapes_user_text():
    a, b = _pair()
    st = _state_for(a, b)
    o = st["open"][0]
    o.update(miss="<script>alert(1)</script>", why="<b>x</b>", restart="<img src=x onerror=1>",
             handoff="/tmp/<i>/HANDOFF.md", title="<u>t</u>")
    html = _render(a, b, st)
    for raw in ("<script>", "<b>x</b>", "<img src=x", "<i>/HANDOFF", "<u>t</u>"):
        assert raw not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


# ---------------------------------------------------------------- 상세 화면


def test_detail_renders_state_line_for_idle_tail():
    conn = tracker.connect()
    a = _mk(conn, "뿌리 이슈")
    b = _mk(conn, "후속", parent_id=a)
    tracker.update(conn, a, state="done")
    conn.close()
    _code, html = issues.render_issue_detail("TOK", b)
    assert 'class="chain-state"' in html and "대기" in _block(html)
    assert f"꼬리 #{b}" not in _block(html)                 # 열린 구성원이 이 쪽 하나(판단 16)
    # 이 쪽 대기 — 띄우기 자리 첫 그림은 「띄우기 전 확인 중」뿐이고 폼이 없다(판단 3)
    block = _block(html)
    assert f'<div class="cs-act" data-frag="/issues/{b}/chainact"' in block and "띄우기 전 확인 중" in block
    assert "<form" not in block
    assert '<noscript><p class="cs-pend"><a href="#launch">확인하지 못했다 — 머리 줄에서 띄우기</a></p></noscript>' in block
    assert 'data-fail="확인하지 못했다 — 머리 줄에서 띄우기" data-fail-href="#launch"' in block
    assert '<section class="card isec" id="sessions"' in html             # 「세션 보기·종료」 착지 자리(판단 9)


def test_detail_survives_chain_state_error(monkeypatch, capsys):
    conn = tracker.connect()
    a = _mk(conn, "뿌리 이슈")
    b = _mk(conn, "후속", parent_id=a)
    conn.close()

    def boom(*args, **kw):
        raise RuntimeError("사슬 판정 실패 시험")

    monkeypatch.setattr(chain_state, "build", boom)
    code, html = issues.render_issue_detail("TOK", b)
    assert code == 200
    assert "계보" in html
    # 실패 상자(판단 23) — 제목·예외 한 줄·「구성원 줄과 아래 접이는 그대로다」·「다시 받기」, 구성원 줄은 남는다
    box = html[html.index('class="chain-state"'):html.index('<div class="rows">')]
    assert '<div class="alert">' in box and "사슬 상태를 읽지 못했다" in box
    assert "RuntimeError: 사슬 판정 실패 시험" in box and "구성원 줄과 아래 접이는 그대로다" in box
    assert re.search(rf'<a class="btn sm ghost nx-b" href="/issues/{b}\?again=\d+#lineage">다시 받기</a>', box)
    assert "chain_state" not in box
    rows = html[html.index('<div class="rows">'):]
    assert f"#{a} " in rows and f"#{b} " in rows and "부모 이슈 지정" in rows
    err = capsys.readouterr().err
    assert f"[issues] 사슬 상태 판정 실패(#{b})" in err and "사슬 판정 실패 시험" in err


def test_detail_aux_lookup_error_keeps_the_state_line(monkeypatch, capsys):
    """보조 조회(기록 원문·선행 확인)가 터져도 멀쩡한 판정을 실패 상자로 바꾸지 않는다(#1964 리뷰)."""
    conn = tracker.connect()
    a = _mk(conn, "뿌리 이슈")
    b = _mk(conn, "후속", parent_id=a)
    conn.close()

    def boom(*args, **kw):
        raise RuntimeError("보조 실패 시험")

    monkeypatch.setattr(issues, "chain_raw_lines", boom)
    monkeypatch.setattr(issues, "chain_known_deps", boom)
    code, html = issues.render_issue_detail("TOK", b)
    assert code == 200 and 'class="chain-state"' in html
    assert "사슬 상태를 읽지 못했다" not in html
    err = capsys.readouterr().err
    assert f"[issues] 기록 원문 찾기 실패(#{b})" in err and f"[issues] 선행 링크 확인 실패(#{b})" in err


def test_retry_href_is_not_a_same_document_fragment():
    """「다시 받기」는 착지 주소(`/issues/N#lineage`)와 조각만 다른 같은 문서 주소가 아니다 — 그러면 다시 받지 않는다."""
    href = issues.chain_retry_path(7)
    assert href.startswith("/issues/7?again=") and href.endswith("#lineage")


def test_detail_calls_build_once(monkeypatch):
    conn = tracker.connect()
    a = _mk(conn, "뿌리 이슈")
    b = _mk(conn, "후속", parent_id=a)
    conn.close()
    calls = []
    real = chain_state.build
    monkeypatch.setattr(chain_state, "build", lambda *a_, **k: (calls.append(1), real(*a_, **k))[1])
    issues.render_issue_detail("TOK", b)
    assert len(calls) == 1


def _card_row_ids(html):
    card = html[html.find("계보"):]
    return [int(x) for x in re.findall(r'<(?:div|a) class="row[^"]*"(?: href="[^"]*"| aria-current="true")?><div class="row-main"><div class="row-name">.*?#(\d+)(?: |</span>)', card)]


def test_detail_card_rows_match_chain_members_under_idea():
    """조각 아래 형제 사슬 — 카드 행과 사슬 구성원(CLI)이 같다(#1955). 형제 B 와 조각은 카드에 서지 않는다."""
    conn = tracker.connect()
    idea = tracker.create(conn, "조각", kind="idea")
    a = _mk(conn, "형제 A", parent_id=idea)
    a2 = _mk(conn, "형제 A 후속", parent_id=a)
    _mk(conn, "형제 B", parent_id=idea)
    want = [m["id"] for m in chain_state.build(conn, a2, live=set())["members"]]
    conn.close()
    _code, html = issues.render_issue_detail("TOK", a2)
    assert _card_row_ids(html) == want == [a, a2]


def test_detail_card_on_idea_page_still_lists_from_the_idea():
    conn = tracker.connect()
    idea = tracker.create(conn, "조각", kind="idea")
    a = _mk(conn, "형제 A", parent_id=idea)
    b = _mk(conn, "형제 B", parent_id=idea)
    conn.close()
    _code, html = issues.render_issue_detail("TOK", idea)
    assert _card_row_ids(html) == [idea, a, b]


# ---------------------------------------------------------------- #1964 계보 카드 다섯 지적(시안 판단 번호)

_GOLDEN_STATE = {
    "root": {"id": 1649, "title": "esqdash 확장 설계", "state": "done"},
    "members": [{"id": 1649, "title": "esqdash 확장 설계", "state": "done", "depth": 0, "role": "root", "cur": False,
                 "outside": False, "end": "완료"},
                {"id": 1653, "title": "esqdash 확장 구현", "state": "doing", "depth": 1, "role": "tail", "cur": True,
                 "outside": False, "end": ""}],
    "open": [{"id": 1653, "title": "esqdash 확장 구현", "state": "doing", "role": "tail", "kind": "broken", "word": "끊김",
              "why": "자동 발사가 막힌 뒤 아무도 안 띄움",
              "miss": "[결정 재개 실패] launch-blocked: 프리플라이트 실패 — x: 경로 없음…",
              "restart": "HANDOFF.md 부터 읽기 → 막힌 원인부터 복구 → 관제소에서 띄우기 (issue-launch 1653)",
              "handoff": "/w/.worktrees/i1653-x/HANDOFF.md", "at": "2026-11-11T11:01:32",
              "next": [{"id": 1700, "title": "다음 판", "auto": True, "launch": "opus"}]}],
    "done": False, "live_unknown": True}
# 판 전(커밋 7c8d248f3) `chain_cli.format_chain` 이 낸 글 그대로 — 카드만 바뀌고 CLI 는 글자까지 같아야 한다(U2·판단 14)
_GOLDEN_CLI = ('사슬 #1649 → #1653  (2단)\n'
               '  #1649 esqdash 확장 설계                         닫힘(완료)\n'
               '▸ #1653 esqdash 확장 구현                         꼬리 · 끊김\n'
               '     왜: 자동 발사가 막힌 뒤 아무도 안 띄움 (11-11 11:01)\n'
               '     막힌 줄: [결정 재개 실패] launch-blocked: 프리플라이트 실패 — x: 경로 없음…\n'
               '     다시: HANDOFF.md 부터 읽기 → 막힌 원인부터 복구 → 관제소에서 띄우기 (issue-launch 1653)\n'
               '     인계: /w/.worktrees/i1653-x/HANDOFF.md\n'
               '     다음: #1700 다음 판 (자동 · opus)\n'
               '※ 세션을 확인하지 못했다 — 도는 중·끊김·지난 예약·닫을 차례는 판정하지 않았다')


def test_format_chain_output_is_byte_identical_to_before():
    import copy
    assert chain_cli.format_chain(copy.deepcopy(_GOLDEN_STATE)) == _GOLDEN_CLI


def _log_at(conn, iid, text, at):
    lid = tracker.add_log(conn, iid, text)
    conn.execute("UPDATE issue_log SET at=? WHERE id=?", (at, lid))
    conn.commit()
    return lid


def test_raw_line_full_text_up_to_400_and_picks_largest_matching_id():
    """판단 12 — 잘린 글(끝 `…`)이면 그 초의 줄 가운데 앞부분이 맞는 가장 큰 id. 400자까지는 그대로 보인다."""
    conn = tracker.connect()
    a = _mk(conn, "끊긴 이슈")
    at = "2026-11-11T11:01:32"
    full = "[결정 재개 실패] launch-blocked: 프리플라이트 실패 — " + "가" * 120 + " (표식 유지, 발사는 관제소에서)"
    _log_at(conn, a, "[결정 재개 실패] 다른 줄", at)                     # 같은 초, 앞부분이 다르다
    first = _log_at(conn, a, full, at)
    second = _log_at(conn, a, full, at)                                  # 같은 초에 같은 글 둘 — 큰 id
    miss = chain_state._clip(full)
    assert miss.endswith("…") and len(miss) == chain_state.MISS_MAX + 1
    got = issues.chain_raw_line(conn, a, miss, at)
    assert got == {"id": second, "text": full} and first < second
    assert issues.chain_raw_line(conn, a, miss, "2026-11-11T11:01:33") is None     # 그 초에 줄이 없다
    assert issues.chain_raw_line(conn, a, full[:50], at) is None                    # 잘리지 않은 글은 찾지 않는다
    conn.close()
    o = _open(a, "끊긴 이슈", "tail", kind="broken", why=BROKEN_WHY, miss=miss, at=at)
    html = issues._chain_raw_html(o, {a: got})
    assert html == ui_esc(full) and "기록에서 전체 보기" not in html


def ui_esc(t):
    import ui
    return ui.esc(t)


def test_raw_line_over_400_links_to_the_log_row_and_no_match_keeps_clip():
    conn = tracker.connect()
    a = _mk(conn, "긴 줄")
    at = "2026-11-12T09:00:00"
    full = "[발사 실패] launch-failed: " + "나" * 600
    lid = _log_at(conn, a, full, at)
    miss = chain_state._clip(full)
    got = issues.chain_raw_line(conn, a, miss, at)
    conn.close()
    o = _open(a, "긴 줄", "tail", kind="broken", miss=miss, at=at)
    html = issues._chain_raw_html(o, {a: got})
    assert html.startswith(ui_esc(full[:issues.CHAIN_RAW_MAX]))
    assert html.endswith(f' <a href="/issues/{a}#log{lid}">… 기록에서 전체 보기</a>')
    # 맞는 줄이 없으면 받은 120자 글 그대로, 링크 없음
    html = issues._chain_raw_html(o, {})
    assert html == ui_esc(miss) and "<a " not in html


def test_detail_shows_full_raw_line_from_the_log():
    """상세가 판정과 같은 연결로 원래 줄을 찾아 카드에 싣는다(판단 12 — #1653 의 157자 전문 꼴)."""
    conn = tracker.connect()
    a = _mk(conn, "뿌리 이슈")
    b = _mk(conn, "후속", parent_id=a)
    tracker.update(conn, a, state="done")
    tracker.add_session(conn, b, "lbl", "", "abcd1234")
    conn.execute("UPDATE issue_session SET created=? WHERE issue_id=?", ("2026-11-10T09:00:00", b))
    full = ("[결정 재개 실패] launch-blocked: 프리플라이트 실패 — ~/.local/state/esqdash/state.json: 경로 없음 · "
            "~/.config/esqdash/config.toml: 경로 없음 (자원 복구 후 발사는 관제소에서) (표식 유지, 발사는 관제소에서)")
    _log_at(conn, b, full, "2026-11-11T11:01:32")
    st = chain_state.build(conn, b, live=set())
    conn.close()
    assert st["open"][0]["kind"] == "broken" and st["open"][0]["miss"].endswith("…")
    _code, html = issues.render_issue_detail("TOK", b)
    import html as _h
    block = _h.unescape(_block(html))
    assert f"기록 원문</span> {full}</p>" in block


def test_ask_and_dep_restart_links_and_quiet_kinds_have_nothing():
    """판단 2 — ask 는 「결정에 답하기」 전체가 `#idec`, dep 은 「#N」만 `#lineage`. 보관·기다림은 링크도 띄우기 자리도 없다."""
    a, b = _pair()
    st = _state_for(a, b, kind="idle", role_b="mid")
    st["members"].append(_member(9001, "꼬리", role="tail", depth=2))
    st["open"] = [_open(9001, "꼬리", "tail", kind="ask", why="결정 9001.2 답 기다림", restart="결정에 답하기"),
                  _open(b, "후속", "mid", kind="dep", why="선행 #7 기다림", restart="선행 #7 끝내기")]
    html = issue_rel.render("tok", _row(b), "/issues", chain=_chain(a, b), state=st, known={7})
    assert '<span class="cs-k">다시</span> <a href="/issues/9001#idec">결정에 답하기</a></p>' in html
    assert '<span class="cs-k">다시</span> 선행 <a href="/issues/7#lineage">#7</a> 끝내기</p>' in html
    # 실존을 확인하지 못한 번호는 링크하지 않는다(죽은 링크 그물)
    assert '<span class="cs-k">다시</span> 선행 #7 끝내기</p>' in _render(a, b, st)
    for kind, restart in (("archived", "보관 해제 뒤 다시 고르기"), ("wait", ""), ("merge", ""), ("held", "")):
        st = _state_for(a, b, kind="idle")
        st["open"][0].update(kind=kind, word=chain_state.KIND_WORD[kind], restart=restart)
        block = _block(_render(a, b, st))
        assert "<a " not in block and "cs-act" not in block and "<form" not in block, kind


def test_act_slot_only_for_broken_and_idle_on_own_page():
    """판단 2·7 — 띄우기 자리는 이 쪽 이슈가 끊김·대기일 때만. 다른 구성원 줄에는 없다."""
    a, b = _pair()
    for kind in ("broken", "idle"):
        st = _state_for(a, b, kind=kind)
        assert f'data-frag="/issues/{b}/chainact"' in _render(a, b, st)
    # 같은 사슬의 다른 쪽(#a 쪽)에서 본 #b 줄 — 이름이 그 쪽 계보로 데려가고 띄우기 자리는 없다
    st = _state_for(a, b)
    st["members"][1]["cur"], st["members"][0]["cur"] = False, True
    html = issue_rel.render("tok", _row(a), "/issues", chain=_chain(a, b), state=st)
    assert f'<a class="cs-who" href="/issues/{b}#lineage">꼬리 #{b}</a>' in html
    assert "chainact" not in html and "<form" not in _block(html)


def test_act_slot_of_reservation_kinds():
    """이슈 #20018 — 지난 예약은 띄울 차례라 자리를 내고, 예약(그날 관제소가 띄운다)과 닫을 차례는 안 낸다."""
    a, b = _pair()
    for kind, has in (("past", True), ("resv", False), ("close", False)):
        html = _render(a, b, _state_for(a, b, kind=kind))
        assert (f'data-frag="/issues/{b}/chainact"' in html) is has, kind


def test_coord_issue_has_no_act_slot():
    a, b = _pair()
    conn = tracker.connect()
    tracker.update(conn, b, tags=tracker.COORD_TAG)
    conn.close()
    st = _state_for(a, b)
    import coord
    assert coord.is_coord(_row(b))
    assert "chainact" not in _render(a, b, st)


def test_run_line_links_to_session_card():
    """판단 9 — 띄운 뒤(도는 중) 이 쪽 줄에 「세션 보기·종료」가 세션 칸(`#sessions`)으로 간다. 띄우기 자리는 없다."""
    a, b = _pair()
    st = _state_for(a, b, kind="idle")
    st["open"][0].update(kind="run", word=chain_state.KIND_WORD["run"], why="세션 abcd1234 도는 중")
    block = _block(_render(a, b, st))
    assert '<p class="cs-sub"><a href="#sessions">세션 보기·종료</a></p>' in block and "chainact" not in block


def test_member_row_pills_follow_chain_kind():
    """판단 18 — 열린 구성원 줄은 사슬 갈래 알약, 닫힌 구성원은 「완료」 그대로."""
    a, b = _pair()
    conn = tracker.connect()
    tracker.update(conn, a, state="done")
    tracker.update(conn, b, state="doing")
    conn.close()
    html = _render(a, b, _state_for(a, b))
    rows = {i: next(r for r in _rows(html) if f"#{i} " in r) for i in (a, b)}
    assert '<span class="pill ok">완료</span>' in rows[a]
    assert '<span class="pill bad"><span class="msr" aria-hidden="true">warning</span> 끊김</span>' in rows[b]
    assert "진행" not in re.sub(r"<[^>]+>", "", rows[b]).replace("후속", "")
    # state 가 없으면 종전 상태 알약
    plain = issue_rel.render("tok", _row(b), "/issues", chain=_chain(a, b))
    assert f'<span class="pill warn">{tracker.STATE_LABEL["doing"]}</span>' in plain


def test_head_and_fold_count_the_members():
    a, b = _pair()
    html = _render(a, b, _state_for(a, b))
    assert '<span class="c">이 일 2건 · 열린 2</span>' in html and "<summary>" in html and "이 일 전체 2건</summary>" in html


def test_broken_pill_is_bad_everywhere():
    """판단 21 — 알약 표 한 줄. 사슬 보기 「그 밖」 줄도 이 표를 읽는다."""
    assert issues.CHAIN_KIND_PILL["broken"] == ("bad", "warning")
    assert issues.CHAIN_KIND_PILL["ask"] == ("warn", "")
    assert issues.CHAIN_KIND_PILL["past"] == ("bad", "event") and issues.CHAIN_KIND_PILL["resv"] == ("acc", "event")


# ---------------------------------------------------------------- HANDOFF 화면(판단 20)


@pytest.fixture
def handoff_repo(tmp_path, monkeypatch):
    import config
    repo = tmp_path / "repo"
    monkeypatch.setattr(config, "MERGE_REPOS", {"r": {"path": str(repo)}})
    return repo


def _handoff(repo, iid, text, sub=".worktrees"):
    d = repo / sub / f"i{iid}-work"
    d.mkdir(parents=True, exist_ok=True)
    p = d / "HANDOFF.md"
    if isinstance(text, bytes):
        p.write_bytes(text)
    else:
        p.write_text(text, encoding="utf-8")
    return p


def test_handoff_page_renders_md_with_back_link(handoff_repo):
    conn = tracker.connect()
    a = _mk(conn, "인계 이슈 <b>")
    conn.close()
    p = _handoff(handoff_repo, a, "# HANDOFF — 제목\n\n### 다음 할 일\n\n- 하나\n- 둘\n")
    code, html = issues.render_handoff(a)
    assert code == 200
    assert f"HANDOFF.md — #{a} 인계 이슈 &lt;b&gt;" in html and "<h3" in html
    assert f'<a href="/issues/{a}#lineage">#{a} 계보로 돌아가기</a>' in html
    assert f'<p class="meta hf-path">{p}</p>' in html and f"{p.stat().st_size:,}바이트" in html


def test_handoff_page_status_codes(handoff_repo, monkeypatch):
    import fileview
    conn = tracker.connect()
    a = _mk(conn, "없음")
    b = _mk(conn, "비밀")
    c = _mk(conn, "큼")
    d = _mk(conn, "글 아님")
    conn.close()
    code, html = issues.render_handoff(a)                                  # 파일 없음
    assert code == 404 and f'href="/issues/{a}#lineage"' in html
    assert issues.render_handoff(999999)[0] == 404                          # 이슈 없음
    # 비밀 자리(.ssh) 아래 — 파일 이름이 아니라 위 조각이 걸린다(조각마다 잰다). find_handoff 는 그 자리를 줄 수 없으니 대역
    secret = _handoff(handoff_repo, b, "비밀", sub=os.path.join(".worktrees", ".ssh"))
    monkeypatch.setattr(chain_state, "find_handoff", lambda iid: str(secret) if iid == b else _real_find(iid))
    code, html = issues.render_handoff(b)
    assert code == 403 and "HANDOFF.md 를 열지 않았다 — 비밀 자리로 보인다" in html and 'class="alert"' in html
    assert "비밀</p>" not in html and f'href="/issues/{b}#lineage"' in html
    monkeypatch.setattr(fileview, "TEXT_MAX_BYTES", 10)
    _handoff(handoff_repo, c, "열 바이트를 넘는 글이다")
    code, html = issues.render_handoff(c)
    assert code == 200 and "HANDOFF.md 가 커서 그리지 않는다" in html and "바이트" in html
    monkeypatch.setattr(fileview, "TEXT_MAX_BYTES", 2 * 1024 * 1024)
    _handoff(handoff_repo, d, b"\xff\xfe\x00bin")
    code, html = issues.render_handoff(d)
    assert code == 200 and "HANDOFF.md 가 글 파일이 아니라 그리지 않는다" in html


_real_find = chain_state.find_handoff


def test_handoff_route_takes_no_path_input(handoff_repo, monkeypatch):
    """GET 만, 경로는 `find_handoff` 뿐 — 쿼리로 다른 경로를 줘도 그 이슈의 HANDOFF 만 그린다."""
    import console
    from helpers import LiveConsole
    conn = tracker.connect()
    a = _mk(conn, "인계")
    conn.close()
    _handoff(handoff_repo, a, "# 진짜 인계\n")
    monkeypatch.setattr(console, "_read_token", lambda: "TOK")
    with LiveConsole() as lc:
        code, body = lc.get(f"/issues/{a}/handoff?path=/etc/passwd")
        assert code == 200 and "진짜 인계" in body and "root:" not in body
        assert lc.get("/issues/999999/handoff")[0] == 404


def test_detail_dep_restart_links_the_real_blocker():
    """상세는 판정과 같은 원천(`open_blockers_map`)으로 선행 번호를 확인해 「#N」을 링크한다(판단 2)."""
    conn = tracker.connect()
    blocker = _mk(conn, "선행")
    a = _mk(conn, "기다리는 이슈")
    tracker.add_dep(conn, a, blocker)
    st = chain_state.build(conn, a, live=set())
    assert issues.chain_known_deps(conn, st) == {blocker}
    conn.close()
    _code, html = issues.render_issue_detail("TOK", a)
    assert f'선행 <a href="/issues/{blocker}#lineage">#{blocker}</a> 끝내기</p>' in _block(html)


def test_card_links_only_the_awaited_issue_in_why_and_miss():
    """이슈 #20094 — 「기다리던 머지가 안 옴 · #N 머지됨」의 기다린 이슈 번호가 까닭과 기록 원문에서 링크가 되고, 다른 번호는 글자다."""
    a, b = _pair()
    st = _state_for(a, b)
    st["open"][0].update(why=f"기다리던 머지가 안 옴 · #{a} 머지됨", miss=f"#{a} 닫힘 · 열린 머지 요청 없음 · #9", refs=[a])
    block = _block(_render(a, b, st))
    assert block.count(f'/issues/{a}">#{a}</a>') == 2
    assert "/issues/9" not in block
