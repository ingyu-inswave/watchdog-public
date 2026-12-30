"""글 속 링크를 거는 자리(이슈 #1638) — 자리마다 맨 URL·경로가 새 창 링크가 되고, 겹친 앵커가 안 생긴다.

경로 판정은 `test_textlinks.py` 가 잰다. 여기는 배선만 본다 — `textlinks.path_href` 를 가짜로 덮어
`docs/` 로 시작하는 경로만 실재한다고 친다. 채팅 말풍선은 플러그인 레인(`plugins/google/tests`)에 있다."""
import re

import pytest

import textlinks
import tracker

_URL = "https://192.0.2.10:8097/issues/1624/report/1499"
_URL_A = f'<a href="{_URL}" target="_blank" rel="noopener">{_URL}</a>'
_PATH_A = '<a href="/x/docs/only1.md#L3" target="_blank" rel="noopener">docs/only1.md:3</a>'
_TEXT = f"리포트 {_URL} · 경로 docs/only1.md:3 · 없는 nope/x.md"


@pytest.fixture(autouse=True)
def fake_paths(monkeypatch):
    def ph(path, line=None):
        if not path.startswith("docs/"):
            return None
        return f"/x/{path}" + (f"#L{line}" if line else "")
    monkeypatch.setattr(textlinks, "path_href", ph)


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


_NESTED_A_RE = re.compile(r"<a\b[^>]*>(?:(?!</a>).)*<a\b", re.S)


def _linked(h):
    assert _URL_A in h and _PATH_A in h, h[:600]
    assert "nope/x.md" in h and 'href="/x/nope' not in h
    assert not _NESTED_A_RE.search(h), "겹친 앵커"
    for tag in ("summary", "button"):
        for inner in re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}>", h, re.S):
            assert _URL_A not in inner and _PATH_A not in inner, f"<{tag}> 안에 링크"


def test_issue_log_item_and_body():
    import issues
    e = {"id": 7, "text": _TEXT + "\n둘째 줄", "at": "2026-11-10T10:00:00", "src_kind": ""}
    item = issues._log_item("tok", 1, "/issues", "/issues/1", e, 0)
    _linked(item)
    assert "<br>둘째 줄" in item
    _linked(issues._log_body(e, "/issues/1"))


def test_issue_log_edit_form_textarea_is_raw():
    """편집 폼(textarea)은 원문 그대로 — 앵커가 들어가면 다음 저장이 마크업째 굳는다."""
    import issues
    e = {"id": 7, "text": _TEXT, "at": "2026-11-10T10:00:00", "src_kind": ""}
    form = issues._log_item("tok", 1, "/issues", "/issues/1", e, 7)
    area = form[form.index("<textarea"):form.index("</textarea>")]
    assert "<a " not in area and "docs/only1.md:3" in area


def test_decision_card_sites(conn):
    """결정 다섯 자리(배경·근거·원문·함께 남긴 글) — summary·button 안엔 없다."""
    import issues
    iid = tracker.create(conn, "링크 시험", size="S")
    lid = tracker.add_log(conn, iid, f"{tracker.DECISION_PREFIX} 눈 승인 — 배경 {_TEXT} — "
                                     f"1) 승인한다 — 근거 {_TEXT} 2) 고친다 — 다시 묻는다 · 기본값(답 없으면): 없음 — 기다린다")
    issues.decision_from_log(conn, iid, lid, tracker.logs(conn, iid)[-1]["text"])
    h = issues.decision_card("tok", iid, "/issues")
    _linked(h)
    why = h[h.index('<details class="why">'):]
    assert _PATH_A in why[:why.index("</details>")]
    src = h[h.index('<details class="srcd">'):]
    assert _PATH_A in src[:src.index("</details>")]


def test_decision_ctx_block():
    import decisions
    _linked(decisions._ctx_block([_TEXT], open_=True))


def test_decision_default_note_memo(conn):
    """기본값 메모(`default_note`) — 「제안 메모」 줄이 링크를 싣는다."""
    import issues
    iid = tracker.create(conn, "메모 시험", size="S")
    text = (f"{tracker.DECISION_PREFIX} 자리 — 배경 글 — 1) 가 — 된다 2) 나 — 안 된다 · "
            f"기본값(답 없으면): 1 · {_TEXT}")
    lid = tracker.add_log(conn, iid, text)
    issues.decision_from_log(conn, iid, lid, text)
    h = issues.decision_card("tok", iid, "/issues")
    memo = h[h.index('<p class="memo">'):]
    _linked(memo[:memo.index("</p>")])


def test_notification_row_links_text_before_issue_refs():
    """알림 상세 줄 — 링크가 먼저다. URL 안 `/issues/1624` 를 이슈 번호로 다시 읽지 않는다.

    상세 줄 끝은 폰 알림의 요지(`notifshape.GIST_MAX` 60자, 이슈 #20425)라 `_TEXT` 가 통째로 안 들어간다 —
    URL 과 경로를 두 행에 나눠 싣는다."""
    import notifications

    def row(body):
        r = {"id": 1, "gate": "", "sent": 1, "is_read": 1, "title": "t", "kind": "decision",
             "body": body, "at": "2026-11-10T10:00:00", "issue_id": None}
        h = notifications._row(r, known={1624})
        assert "…" not in h and not _NESTED_A_RE.search(h), h
        return h

    h = row(f"리포트 {_URL} · #1624")
    assert _URL_A in h and '<a href="/issues/1624">#1624</a>' in h
    assert h.count("/issues/1624") == 3           # URL 링크의 href·글자 둘 + 맨 `#1624` 하나
    h = row("경로 docs/only1.md:3 · 없는 nope/x.md")
    assert _PATH_A in h and "nope/x.md" in h and 'href="/x/nope' not in h


def test_notification_url_fragment_is_not_issue_ref():
    import notifications
    u = "https://x.example/a/#12"                  # `/#12` — 링크를 뒤에 걸면 `#12` 가 이슈 참조로 먼저 잡힌다
    r = {"id": 1, "gate": "", "sent": 1, "is_read": 1, "title": "t", "kind": "decision",
         "body": f"보라 {u}", "at": "2026-11-10T10:00:00", "issue_id": None}
    h = notifications._row(r, known={12})
    assert f'<a href="{u}" target="_blank" rel="noopener">{u}</a>' in h
    assert '/issues/12"' not in h


def test_notification_cut_url_is_not_linked():
    """120자 컷이 주소 한가운데를 지나면 그 끝 낱말은 링크하지 않는다 — 잘린 주소는 틀린 주소다."""
    import notifications
    u = "https://x.example/" + "a" * 200
    r = {"id": 1, "gate": "", "sent": 1, "is_read": 1, "title": "t", "kind": "decision",
         "body": f"https://x.example/whole 다음 {u}", "at": "2026-11-10T10:00:00", "issue_id": None}
    h = notifications._row(r)
    assert '<a href="https://x.example/whole" target="_blank" rel="noopener">' in h
    assert h.count("<a href=\"https://x.example/") == 1 and "…" in h


def test_merge_queue_green_line_keeps_title_attr():
    import merge_queue
    row = {"id": 1, "state": "merged", "branch": "feat", "base": "develop", "repo": "edge",
           "issue_id": 7, "created": "2026-09-04T10:00:00+09:00", "green": _TEXT,
           "detail": "0123456789abcdef0123456789abcdef01234567 --no-ff 머지"}
    h = merge_queue._req_detail("tok", row)
    line = h[h.index("초록: "):]
    _linked(line[:line.index("</p>")])
    title = re.search(r'title="([^"]*)"', h[h.index('<p class="meta" style'):]).group(1)
    assert "<a" not in title and "&lt;a" not in title and "docs/only1.md:3" in title


def test_inbox_log_row(tmp_path, monkeypatch):
    import inbox
    p = str(tmp_path / "t.db")
    monkeypatch.setattr(tracker, "DB_PATH", p)
    c = tracker.connect(p)
    try:
        inbox.handle_new({"text": ["조각 하나\n본문"]})
        iid = tracker.list_ideas(c)[0]["id"]
        tracker.add_log(c, iid, _TEXT)
    finally:
        c.close()
    h = inbox.render_detail("tok", iid)
    row = h[h.index('<div class="row"><div class="row-main">리포트'):]
    _linked(row[:row.index("</div>")])


def test_md_html_issue_body():
    import mdrender
    h = mdrender.md_html(f"## 제목 docs/only1.md\n\n{_TEXT}\n\n| a |\n|---|\n| docs/only1.md:3 |")
    _linked(h)
    assert '<h4>제목 <a href="/x/docs/only1.md"' in h


# --- 이슈 #1641 — 처리된 결정 행·되돌림 행·답·제목·보기 글 ------------------------------

def _answered(conn, by):
    iid = tracker.create(conn, "처리 행 시험", size="S")
    did = tracker.add_decision(conn, iid, title=f"제목 {_TEXT}", body=f"배경 {_TEXT}",
                               options=[f"가 {_TEXT}", "나"], default_opt=1)
    tracker.answer_decision(conn, did, answer=f"1) 가 {_TEXT}", answer_opt=1, by=by)
    return iid, did


def test_decision_readonly_row_links_title_body_answer(conn):
    """`/decisions?f=all` 의 처리된 결정 행 — 제목·본문·답 알약이 링크를 싣는다(1차는 답 전 카드에만 걸었다)."""
    import decisions
    iid, _did = _answered(conn, "user")
    row = [r for r in tracker.decisions(conn, iid)][0]
    h = decisions._decision_row("tok", row, readonly=True)
    _linked(h)
    name = h[h.index('<div class="row-name">'):]
    _linked(name[:name.index("</div>")])
    metas = re.findall(r'<p class="meta">(.*?)</p>', h, re.S)
    assert len(metas) == 2
    _linked(metas[0])                              # 본문
    _linked(metas[1])                              # 답 알약


def test_decisions_page_all_view_links_handled_row(conn):
    """화면 꼴 그대로 — `render_page(f=all)` 에 그 행이 링크를 싣고 나온다."""
    import decisions
    _iid, did = _answered(conn, "user")
    h = decisions.render_page("tok", {"f": ["all"]})
    row = h[h.index(f'id="d{did}"'):]
    _linked(row[:row.index('</div></div>')])


def test_evening_sheet_panel_links_title_and_reason_not_buttons(conn):
    """저녁 한 장의 판 — 제목과 배경 글이 링크, 행과 보기 단추 안엔 없다."""
    import decisions
    _answered(conn, "default-auto")
    h = decisions.render_page("tok", {"f": ["revert"]})
    li = h[h.index('<li class="ev-row'):]
    li = li[:li.index("</template>")]
    _linked(li)
    _linked(li[li.index('<div class="ev-bg">'):])
    name = li[li.index('<h2 tabindex="-1">'):]
    _linked(name[:name.index("</h2>")])
    assert not any("<a " in b for b in re.findall(r"<button.*?</button>", li, re.S))


def test_decision_open_row_title_and_option_text(conn):
    """답 전 카드의 제목(h3)·보기 글도 링크를 싣는다 — 속성(aria-label·data-short) 안엔 앵커가 안 들어간다."""
    import issues
    iid = tracker.create(conn, "열린 행 시험", size="S")
    tracker.add_decision(conn, iid, title=f"제목 {_TEXT}", body="배경 글",
                         options=[f"가 {_TEXT}", "나"])
    h = issues.decision_card("tok", iid, "/issues")
    t = h[h.index('<h3 class="dec-t">'):]
    _linked(t[:t.index("</h3>")])
    head = h[h.index('<div class="txt"><div class="head">'):]
    assert _URL_A in head[:head.index("</div>")]   # 보기 1 의 머리 글(` · ` 뒤는 「근거 보기」 접이로 간다)
    for attr in re.findall(r'(?:aria-label|data-short|title)="([^"]*)"', h):
        assert "<a" not in attr
