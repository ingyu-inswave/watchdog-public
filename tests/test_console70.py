"""관제소 개선사항 9건(이슈 #70) — 항목별 계약.

파일 하나에 모은 이유: 한 판의 두 기능이 서로를 깨는데 둘 다 초록일 수 있다
(#68 브리프 durable) — 목록 재편(1·7)과 PIN(8), 병합(3)과 계보처럼 같은
데이터를 건드리는 항목들을 함께 지나는 그물을 같은 자리에 둔다."""
import io
import urllib.request

import issue_file
import issue_file_view
import issues
import search
import tracker
import workspan
import ui
from helpers import LiveConsole, css_rule as _rule, sync_index

# 「완료」 줄의 여는 마커(이슈 #2344 판단 35 — 완료 접이 카드를 갈음했다).
# class 까지 잡아야 미결 카드가 아닌 그 줄 하나만 문다.
_DONE_CARD = '<div class="card iss-done"'


def _conn():
    return tracker.connect()


def _mk(conn, title="이슈", **kw):
    return tracker.create(conn, title, size=kw.pop("size", "M"), **kw)


# ── 항목 9: 툴팁 상자가 레이아웃을 벗어나 문서 폭을 늘리면 안 된다 ──────────

def test_tip_bubble_takes_no_layout_space_by_default():
    """opacity:0 만으로는 상자가 레이아웃에 남아 오른쪽 끝 버튼의 상자가 문서
    폭을 늘린다(360px 뷰포트에서 469px 실측) — 폰의 fixed 하단 내비가 layout
    viewport 기준으로 서서 다섯 칸 중 마지막 칸이 화면 밖으로 나갔다."""
    assert "display:none" in _rule(ui.CSS, "[data-tip]::after")


def test_tip_bubble_reappears_when_shown():
    """display:none 을 넣었으면 표시 갈래 둘(롱프레스·hover)이 그걸 되집어야
    한다 — 한쪽만 고치면 폰이나 마우스 중 하나에서 툴팁이 영영 안 뜬다."""
    assert "display:block" in _rule(ui.CSS, "[data-tip].tipon::after")
    css = ui.CSS
    i = css.index("@media (hover:hover)")
    block = css[i:css.index("\n}", i)]
    assert "[data-tip]:hover::after{display:block" in block


# ── 항목 8: PIN ─────────────────────────────────────────────────────────

def test_pin_does_not_touch_shared_order():
    """PIN 은 /issues 렌더 계층 전용이다 — _ORDER 에 들어가면 plan 예측 큐까지
    순서가 바뀌어 rank("내가 옮긴 순서") 계약이 깨진다."""
    assert "pinned" not in tracker._ORDER


def test_set_pinned_roundtrip_and_stale_untouched():
    conn = _conn()
    iid = _mk(conn)
    before = tracker.get(conn, iid)["updated"]
    assert tracker.set_pinned(conn, iid, 1)
    row = tracker.get(conn, iid)
    conn.close()
    assert row["pinned"] == 1
    assert row["updated"] == before      # 핀만 꽂았는데 정체 판정 리셋 금지


def test_pinned_issue_floats_above_everything_even_done():
    """"상태에 구분없이 최상위" — done 이어도 핀이면 미결 카드 맨 위다."""
    conn = _conn()
    top = _mk(conn, "핀완료")
    tracker.update(conn, top, state="done")
    tracker.set_pinned(conn, top, 1)
    other = _mk(conn, "보통이슈", prio="high")
    conn.close()
    html = issues.render_issues_page("tok")
    live_card = html[:html.index(_DONE_CARD)] if _DONE_CARD in html else html
    # '#N' 원시 대조 금지 — CSS 색상 hex(#14171a 등)에 걸린다(작성 중 실측).
    assert "핀완료" in live_card
    assert live_card.index("핀완료") < live_card.index("보통이슈")


def test_chain_pin_marks_collapsed_row():
    """숨은 구성원의 핀이 접힌 대표 행에 안 보이면 '핀 꽂았는데 사라졌다'."""
    conn = _conn()
    root = _mk(conn, "루트")
    child = _mk(conn, "후속", parent_id=root)
    tracker.update(conn, root, state="done")
    tracker.set_pinned(conn, root, 1)
    rows = tracker.collapse_chains(conn, tracker.list_issues(conn))
    conn.close()
    rep = [r for r in rows if r["id"] == child][0]
    assert rep["_pinned"] == 1


def test_pin_route_toggles(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    with LiveConsole() as c:
        code, loc, _ = c.post(f"/issues/{iid}/pin", {}, token="tok")
    assert code == 302 and loc == f"/issues/{iid}"
    conn = _conn()
    row = tracker.get(conn, iid)
    conn.close()
    assert row["pinned"] == 1
    # trip-wire: 이 elif 가 없으면 handle_update 로 새어 제목이 빈 값 경고가
    # 뜨거나 상태가 open 으로 덮인다 — 302 + pinned=1 이 그 부재를 잡는다.
    assert row["title"] == "이슈" and row["state"] == "open"


# ── 항목 1·7: 완료 별도 목록 · 최근 완료가 위 ───────────────────────────

def test_done_issues_are_one_line_to_the_made_view():
    """완료는 미결 카드와 갈라 서되, 행을 싣지 않고 수와 만든 순 「끝남」 링크 한 줄이다(이슈 #2344 판단 35 —
    접이 카드가 2천 행을 한 덩이로 펼쳤다)."""
    conn = _conn()
    live = _mk(conn, "미결")
    done = _mk(conn, "끝난것")
    tracker.update(conn, done, state="done")
    conn.close()
    html = issues.render_issues_page("tok")
    assert _DONE_CARD in html
    live_card = html[:html.index(_DONE_CARD)]
    done_card = html[html.index(_DONE_CARD):]
    assert "미결" in live_card and "끝난것" not in live_card
    assert "끝난것" not in done_card
    assert "완료 <b>1</b> — 만든 순 「끝남」에서 만든 날로 묶어 본다" in done_card
    assert 'href="/issues?view=made&amp;state=done" data-keepq' in done_card
    assert live is not None and done is not None


def test_done_line_carries_the_filter_word_and_counts_the_matching_done():
    """거르기 글(`q`)이 있으면 수는 그 글에 맞는 완료 수고, 링크도 그 글을 싣는다."""
    conn = _conn()
    a = _mk(conn, "사과 끝")
    b = _mk(conn, "배 끝")
    _mk(conn, "사과 남음")
    tracker.update(conn, a, state="done")
    tracker.update(conn, b, state="done")
    conn.close()
    html = issues.render_issues_page("tok", q="사과")
    done_card = html[html.index(_DONE_CARD):]
    assert "완료 <b>1</b>" in done_card
    assert 'href="/issues?view=made&amp;state=done&amp;q=%EC%82%AC%EA%B3%BC"' in done_card


def test_done_line_number_is_the_made_view_done_total():
    """「완료」 줄의 수는 링크가 닿는 만든 순 「끝남」의 수다 — 상태별이 사슬을 접어 센 수가 아니다. 사슬 시작점이 닫히고
    후속이 열려 있으면 그 시작점은 일이 안 끝나 「끝남」이 아니라 「닫힘 · 일 아직」 칸과 제 줄이 센다(이슈 #20270)."""
    conn = _conn()
    a = _mk(conn, "사과 시작")
    _mk(conn, "사과 후속", parent_id=a)
    b = _mk(conn, "사과 끝")
    c = _mk(conn, "배 끝")
    for i in (a, b, c):
        tracker.update(conn, i, state="done")
    pend = workspan.pending_ids(workspan.index(conn))
    want_all = tracker.made_rows(conn, state="done", pend=pend)["total"]
    want_q = tracker.made_rows(conn, state="done", q="사과", pend=pend)["total"]
    assert tracker.made_count(conn, state="done", pend=pend) == want_all
    assert tracker.made_count(conn, "사과", state="done", pend=pend) == want_q
    assert tracker.made_count(conn, "사과", state="pend", pend=pend) == 1
    conn.close()
    assert pend == {a} and (want_all, want_q) == (2, 1)
    for q, want in (("", want_all), ("사과", want_q)):
        done_card = (h := issues.render_issues_page("tok", q=q or None))[h.index(_DONE_CARD):]
        assert f"완료 <b>{want:,}</b> — 만든 순 「끝남」에서 만든 날로 묶어 본다" in done_card
        assert "닫힘 · 일 아직 <b>1</b> — " in done_card and "view=made&amp;state=pend" in done_card


def test_done_line_drops_the_number_under_a_filter_the_link_cannot_carry():
    """링크는 거르기 글만 싣는다 — 태그 거르기가 서 있으면 줄의 수와 누른 뒤 수가 갈라지므로 수 없이 낱말만 낸다."""
    conn = _conn()
    a = _mk(conn, "끝 태그", tags="x")
    _mk(conn, "남음 태그", tags="x")
    _mk(conn, "끝 맨")
    tracker.update(conn, a, state="done")
    conn.close()
    html = issues.render_issues_page("tok", tag="x")
    done_card = html[html.index(_DONE_CARD):]
    assert "<span>완료 — 만든 순 「끝남」에서 만든 날로 묶어 본다</span>" in done_card
    assert "완료 <b>" not in done_card
    assert 'href="/issues?view=made&amp;state=done" data-keepq' in done_card


def test_done_state_filter_also_newest_first():
    conn = _conn()
    a = _mk(conn, "먼저끝")
    b = _mk(conn, "나중끝")
    for i in (a, b):
        tracker.update(conn, i, state="done")
    conn.execute("UPDATE issue SET done_at='2026-08-01T09:00:00' WHERE id=?", (a,))
    conn.execute("UPDATE issue SET done_at='2026-08-18T09:00:00' WHERE id=?", (b,))
    conn.commit()
    conn.close()
    html = issues.render_issues_page("tok", state="done")
    assert html.index("나중끝") < html.index("먼저끝")
    assert a is not None and b is not None


# ── 항목 2: 세션 행 발사 옵션 표기 ──────────────────────────────────────

def test_session_row_shows_stamped_options():
    conn = _conn()
    iid = _mk(conn)
    tracker.add_session(conn, iid, "i1x1", "", "abcd1234", auto_next=1,
                        ctx_max=60, model="opus", effort="high",
                        skip_perms=1, notify=1)
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    assert "opus" in html and "effort high" in html and "ctx 60%" in html
    assert "알림" in html and '· <b class="danger">권한 확인 생략</b>' in html and "⚠권한생략" not in html
    # 「이어발사」 표시는 걷었다 — 넘기는 세 길이 그 값을 안 본다(이슈 #1481)
    assert "이어발사" not in html


def test_session_row_old_rows_omit_missing_options():
    """옛 행(빈 model·effort)은 그 조각을 생략한다 — 'effort ' 빈 꼬리 금지."""
    conn = _conn()
    iid = _mk(conn)
    tracker.add_session(conn, iid, "i1x1", "", "abcd1234")
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    assert "effort" not in html[html.index("i1x1"):html.index("i1x1") + 400]


# ── 항목 3: 병합 + 롤백 ─────────────────────────────────────────────────

def _two(conn):
    a = _mk(conn, "이슈A", tags="x", state="doing")
    b = _mk(conn, "이슈B", tags="y")
    return a, b


def test_merge_register_creates_one_and_closes_sources():
    conn = _conn()
    a, b = _two(conn)
    new_id, err = tracker.merge_register(conn, [a, b], "병합본", "본문")
    assert err is None
    row = tracker.get(conn, new_id)
    assert row["state"] == "open" and row["tags"] == "x,y"
    assert tracker.get(conn, a)["state"] == "done"
    assert tracker.get(conn, b)["state"] == "done"
    m = tracker.merge_of(conn, new_id)
    conn.close()
    assert [s["issue_id"] for s in m["srcs"]] == sorted([a, b])
    assert {s["prev_state"] for s in m["srcs"]} == {"doing", "open"}


def test_merge_register_rejections():
    conn = _conn()
    a, b = _two(conn)
    done = _mk(conn, "완료건")
    tracker.update(conn, done, state="done")
    assert tracker.merge_register(conn, [a], "t", "")[0] is None
    assert tracker.merge_register(conn, [a, a], "t", "")[0] is None
    assert tracker.merge_register(conn, [a, 99999], "t", "")[0] is None
    assert tracker.merge_register(conn, [a, done], "t", "")[0] is None
    assert tracker.merge_register(conn, [a, b], "", "")[0] is None
    # 위 거절들이 아무것도 닫지 않았어야 한다
    assert tracker.get(conn, a)["state"] == "doing"
    conn.close()


def test_merge_source_cannot_join_two_merges():
    conn = _conn()
    a, b = _two(conn)
    new_id, _ = tracker.merge_register(conn, [a, b], "1차", "")
    c = _mk(conn, "이슈C")
    tracker.update(conn, a, state="open")     # 수동 재열림
    got = tracker.merge_register(conn, [a, c], "2차", "")
    conn.close()
    assert got[0] is None and "이미 다른 병합" in got[1]


def test_merge_rollback_restores_and_deletes():
    conn = _conn()
    a, b = _two(conn)
    new_id, _ = tracker.merge_register(conn, [a, b], "병합본", "")
    restored, err = tracker.merge_rollback(conn, new_id)
    assert err is None and sorted(restored) == sorted([a, b])
    assert tracker.get(conn, a)["state"] == "doing"   # 병합 전 상태로
    assert tracker.get(conn, b)["state"] == "open"
    assert tracker.get(conn, new_id) is None          # 병합 이슈는 사라진다
    assert tracker.merge_of(conn, new_id) is None     # 기록도 사라진다
    conn.close()


def test_merge_rollback_on_plain_issue_refuses():
    conn = _conn()
    iid = _mk(conn)
    got = tracker.merge_rollback(conn, iid)
    conn.close()
    assert got[0] is None and tracker.get(_conn(), iid) is not None


def test_merge_api_route_header_token(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    a, b = _two(conn)
    conn.close()
    with LiveConsole() as c:
        req = urllib.request.Request(
            c.base + f"/issues/merge?srcs={a},{b}&title=%EB%B3%91%ED%95%A9",
            data="본문".encode(), method="POST",
            headers={"X-Watchdog-Token": "tok"})
        with urllib.request.urlopen(req, timeout=10) as r:
            out = r.read().decode()
            assert r.status == 200
    assert out.startswith("merged #")
    # 토큰 없으면 403 (fail-closed)
    with LiveConsole() as c:
        req = urllib.request.Request(
            c.base + f"/issues/merge?srcs={a},{b}&title=x",
            data=b"", method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
        assert code == 403


def test_merge_launch_route_fires_once_session(monkeypatch):
    import console
    import dispatch
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    calls = []
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda prompt, seq, **kw: (calls.append((prompt, kw))
                                                   or ("lbl", 0, "ok")))
    conn = _conn()
    a, b = _two(conn)
    conn.close()
    with LiveConsole() as c:
        code, loc, _ = c.post("/issues/merge-launch",
                              {"merge_ids": [str(a), str(b)]}, token="tok")
    assert code == 302 and loc == "/issues"
    assert len(calls) == 1 and calls[0][1].get("once") is True
    prompt = calls[0][0]
    assert f"#{a}" in prompt and "이슈B" in prompt and "issue-merge" in prompt
    # 발사 로그(연타 가드 근거)가 남는다 — 가드는 "[병합 발사]" prefix 만
    # 잡는다(merge_register 의 "[병합] … 생성" 로그와 구분).
    conn = _conn()
    assert any(e["text"].startswith("[병합 발사]")
               for e in tracker.logs(conn, a))
    conn.close()


def test_merge_launch_needs_two(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    a = _mk(conn)
    conn.close()
    with LiveConsole() as c:
        code, _loc, body = c.post("/issues/merge-launch",
                                  {"merge_ids": [str(a)]}, token="tok")
    assert code == 200 and "2건부터" in body


def test_merge_guard_blocks_relaunch(monkeypatch):
    import dispatch
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("lbl", 0, "ok"))
    conn = _conn()
    a, b = _two(conn)
    rows = [tracker.get(conn, a), tracker.get(conn, b)]
    assert issues._launch_merge(conn, rows) is None
    got = issues._launch_merge(conn, rows)
    conn.close()
    assert got and "이미 발사" in got


def test_merged_issue_detail_offers_rollback():
    conn = _conn()
    a, b = _two(conn)
    new_id, _ = tracker.merge_register(conn, [a, b], "병합본", "")
    conn.close()
    _code, html = issues.render_issue_detail("tok", new_id)
    assert "merge-rollback" in html and "병합 롤백" in html
    assert "이슈A" in html and "이슈B" in html    # 원본 나열('#N'은 hex 충돌)
    # 원본 이슈 상세엔 롤백 버튼이 없다(롤백 입구는 병합 이슈 하나)
    _code, src_html = issues.render_issue_detail("tok", a)
    assert "merge-rollback" not in src_html


def test_merge_rollback_route(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    a, b = _two(conn)
    new_id, _ = tracker.merge_register(conn, [a, b], "병합본", "")
    conn.close()
    with LiveConsole() as c:
        code, loc, _ = c.post(f"/issues/{new_id}/merge-rollback", {},
                              token="tok")
    assert code == 302 and loc == "/issues"
    conn = _conn()
    assert tracker.get(conn, new_id) is None
    assert tracker.get(conn, a)["state"] == "doing"
    conn.close()


def test_merge_mode_renders_checkboxes_without_nested_forms():
    conn = _conn()
    a, b = _two(conn)
    done = _mk(conn, "끝난것")
    tracker.update(conn, done, state="done")
    conn.close()
    html = issues.render_issues_page("tok", merge=True)
    form_i = html.index("/issues/merge-launch")
    form_end = html.index("</form>", form_i)
    inner = html[form_i:form_end]
    assert 'name="merge_ids"' in inner
    assert "<form" not in inner          # 폼 중첩(HTML 위반) 금지
    # 완료 행(별도 카드)엔 체크박스가 없다
    done_card = html[html.index(_DONE_CARD):]
    assert 'name="merge_ids"' not in done_card


# ── 항목 4: 파일 첨부 ───────────────────────────────────────────────────

def _multipart(fields, filename, filedata,
               boundary="----WebKitFormBoundaryX"):
    buf = io.BytesIO()
    for k, v in fields.items():
        buf.write(f"--{boundary}\r\nContent-Disposition: form-data; "
                  f'name="{k}"\r\n\r\n{v}\r\n'.encode())
    buf.write(f"--{boundary}\r\nContent-Disposition: form-data; "
              f'name="file"; filename="{filename}"\r\n'
              "Content-Type: application/octet-stream\r\n\r\n".encode())
    buf.write(filedata)
    buf.write(f"\r\n--{boundary}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={boundary}"


def test_parse_multipart_roundtrip_utf8_filename():
    body, ctype = _multipart({"token": "tok"}, "참고자료.png", b"\x89PNG\x00")
    fields, files = issue_file.parse_multipart(body, ctype)
    assert fields["token"] == ["tok"]
    assert files[0]["filename"] == "참고자료.png"
    assert files[0]["data"] == b"\x89PNG\x00"


def test_parse_multipart_rejects_non_multipart():
    assert issue_file.parse_multipart(b"a=1", "application/x-www-form-urlencoded") \
        == (None, None)


def test_parse_multipart_skips_empty_file_input():
    """<input type=file> 미선택 제출은 filename="" — 파일로 세면 빈 첨부가 생긴다."""
    body, ctype = _multipart({"token": "t"}, "", b"")
    _fields, files = issue_file.parse_multipart(body, ctype)
    assert files == []


def test_file_save_read_delete_roundtrip():
    conn = _conn()
    iid = _mk(conn)
    fid = issue_file.save(conn, iid, "로그.txt", b"hello")
    assert issue_file.read(conn, iid, fid) == b"hello"
    # 이슈 경계 — 남의 이슈 번호로는 못 읽는다
    other = _mk(conn, "남")
    assert issue_file.read(conn, other, fid) is None
    assert issue_file.delete(conn, iid, fid) is True
    assert issue_file.read(conn, iid, fid) is None
    conn.close()


def test_file_download_headers_never_inline():
    """인라인 렌더 금지 — 업로드 HTML 이 콘솔 오리진에서 열리면 리포트 CSP 가
    막은 표면(토큰 탈취)이 다시 열린다."""
    hs = dict(issue_file_view.download_headers({"name": "한글 이름.pdf"}, 3))
    assert hs["Content-Type"] == "application/octet-stream"
    assert hs["X-Content-Type-Options"] == "nosniff"
    cd = hs["Content-Disposition"]
    assert cd.startswith('attachment; filename="file3.pdf"')
    assert "filename*=UTF-8''" in cd


def test_file_upload_route_multipart(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    body, ctype = _multipart({"token": "tok"}, "캡처.png", b"IMG")
    with LiveConsole() as c:
        req = urllib.request.Request(
            c.base + f"/issues/{iid}/file", data=body, method="POST",
            headers={"Content-Type": ctype})

        class _NR(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **kw):
                return None
        opener = urllib.request.build_opener(_NR)
        try:
            with opener.open(req, timeout=10) as r:
                code, loc = r.status, r.headers.get("Location", "")
        except urllib.error.HTTPError as e:
            code, loc = e.code, e.headers.get("Location", "")
        assert code == 302 and loc == f"/issues/{iid}"
        # 내려받기 라우트
        code2, text = c.get(f"/issues/{iid}/file/1")
        assert code2 == 200 and text == "IMG"
        # 삭제 경로로 GET 하면 본문이 나오면 안 된다
        code3, _t = c.get(f"/issues/{iid}/file/1/delete")
        assert code3 == 404


def test_file_upload_route_rejects_bad_token(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    body, ctype = _multipart({"token": "wrong"}, "x.txt", b"X")
    with LiveConsole() as c:
        req = urllib.request.Request(
            c.base + f"/issues/{iid}/file", data=body, method="POST",
            headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                code = r.status
        except urllib.error.HTTPError as e:
            code = e.code
    assert code == 403
    conn = _conn()
    assert tracker.files_for(conn, iid) == []
    conn.close()


def test_prompt_includes_attachment_curl_only_when_present():
    conn = _conn()
    iid = _mk(conn, "첨부이슈")
    row = tracker.get(conn, iid)
    before = issues.session_prompt(row)
    issue_file.save(conn, iid, "참고.txt", b"ref")
    after = issues.session_prompt(row)
    conn.close()
    assert "첨부 파일" not in before          # 없으면 종전과 같은 꼴
    assert "첨부 파일" in after and "curl -s -o" in after
    assert f"/issues/{iid}/file/" in after


def test_issue_delete_removes_file_rows_and_files():
    conn = _conn()
    iid = _mk(conn)
    fid = issue_file.save(conn, iid, "a.txt", b"A")
    p = issue_file.path_for(iid, fid)
    issues.handle_delete(iid, {"token": ["t"]})
    import os
    assert not os.path.exists(p)
    assert tracker.files_for(conn, iid) == []
    conn.close()


# ── 항목 5: 편집 폼 라벨·2열 ────────────────────────────────────────────

def test_edit_form_has_labels_and_rows():
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    pane = html[html.index('class="pane edit"'):html.index("<!--/bodycard-->")]
    for label in ("제목", "상태", "우선순위", "부류", "소요 규모", "마감",
                  "약속일", "오늘로 올리기", "전달 채널", "요청자", "태그(콤마)"):
        assert f'<span class="flabel">{label}</span>' in pane, label
    assert pane.count('class="formrow"') >= 5
    assert 'name="due"' in pane and 'name="promised"' in pane


def test_field_css_exists():
    assert "flex:1" in _rule(ui.CSS, ".field")
    assert "display:block" in _rule(ui.CSS, ".flabel")


# ── 항목 6: 이슈번호 검색 ───────────────────────────────────────────────

def test_list_issues_finds_by_number_and_hash():
    conn = _conn()
    iid = _mk(conn, "숫자와 무관한 제목")
    assert [r["id"] for r in tracker.list_issues(conn, q=str(iid))] \
        .count(iid) == 1
    assert [r["id"] for r in tracker.list_issues(conn, q=f"#{iid}")] \
        .count(iid) == 1
    # 번호꼴이 아니면 종전 LIKE 그대로 — 제목 매칭이 산다
    assert [r["id"] for r in tracker.list_issues(conn, q="무관한")] == [iid]
    conn.close()


def test_unified_search_finds_issue_by_number():
    conn = _conn()
    iid = _mk(conn, "제목에 숫자 없음")
    conn.close()
    sync_index(["tracker"])
    hits = search.search_all(f"#{iid}")["이슈"]
    assert any(h["href"] == f"/issues/{iid}" for h in hits)


# ── 독립 리뷰(2026-08-19) 반영분 ─────────────────────────────────────────

def test_deleting_merged_issue_frees_sources_for_remerge():
    """리뷰 I2 — 병합 이슈를 롤백 아닌 **삭제**로 지우면 기록 고아가 남아
    원본 재병합이 영구 거절되고 롤백 입구는 404 였다. delete 가 기록도 지운다."""
    conn = _conn()
    a, b = _two(conn)
    new_id, _ = tracker.merge_register(conn, [a, b], "병합본", "")
    tracker.delete(conn, new_id)
    assert tracker.merge_of(conn, new_id) is None
    assert not tracker.is_merge_source(conn, a)
    # 원본을 다시 열면 재병합이 된다
    tracker.update(conn, a, state="open")
    tracker.update(conn, b, state="open")
    new2, err = tracker.merge_register(conn, [a, b], "재병합", "")
    conn.close()
    assert err is None and new2 is not None


def test_rollback_reports_partial_when_delete_fails(monkeypatch):
    """리뷰 I1 계열 — 복원 커밋 뒤 삭제가 죽으면 '아무것도 안 바뀜'은 거짓.
    (restored, err) 로 반만 됐음을 말하고, 기록·이슈가 함께 남아 재시도가 된다."""
    import sqlite3 as _sq3
    conn = _conn()
    a, b = _two(conn)
    new_id, _ = tracker.merge_register(conn, [a, b], "병합본", "")
    real_delete = tracker.delete

    def boom(c, i):
        raise _sq3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "delete", boom)
    restored, err = tracker.merge_rollback(conn, new_id)
    assert sorted(restored) == sorted([a, b]) and err and "복원됐지만" in err
    assert tracker.get(conn, a)["state"] == "doing"    # 복원은 사실
    assert tracker.merge_of(conn, new_id) is not None  # 재시도 길이 남는다
    monkeypatch.setattr(tracker, "delete", real_delete)
    restored2, err2 = tracker.merge_rollback(conn, new_id)
    conn.close()
    assert err2 is None and tracker.get(_conn(), new_id) is None


def test_merge_register_log_does_not_trip_launch_guard(monkeypatch):
    """가드 prefix 는 발사 로그만 — merge_register 의 '[병합] … 생성' 로그가
    갓 만든 병합 이슈의 재병합을 '이미 발사됐다'로 오도 거절하면 안 된다."""
    import dispatch
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda *a, **kw: ("lbl", 0, "ok"))
    conn = _conn()
    a, b = _two(conn)
    new_id, _ = tracker.merge_register(conn, [a, b], "병합본", "")
    c = _mk(conn, "이슈C")
    rows = [tracker.get(conn, new_id), tracker.get(conn, c)]
    got = issues._launch_merge(conn, rows)
    conn.close()
    assert got is None


def test_merge_launch_precheck_blocks_merge_source(monkeypatch):
    """등록 단계 400 은 세션만 본다 — 화면에서 셀 수 있는 거절(이미 다른
    병합의 원본)은 발사 전에 잘라야 사용자가 이유를 본다."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = _conn()
    a, b = _two(conn)
    tracker.merge_register(conn, [a, b], "병합본", "")
    tracker.update(conn, a, state="open")       # 수동 재열림(원본 박제는 남음)
    c = _mk(conn, "이슈C")
    conn.close()
    with LiveConsole() as c2:
        code, _loc, body = c2.post("/issues/merge-launch",
                                   {"merge_ids": [str(a), str(c)]}, token="tok")
    assert code == 200 and "이미 다른 병합의 원본" in body


def test_upload_partial_save_is_reported_honestly(monkeypatch):
    """리뷰 I3 — 파일 쓰기 실패 후 롤백까지 죽으면 유령 메타 행이 남는다.
    그 갈래를 '아무것도 바뀌지 않았다'로 말하면 거짓이다."""
    import os as _os
    import sqlite3 as _sq3

    def bad_replace(a, b):
        raise OSError("disk full")
    monkeypatch.setattr(_os, "replace", bad_replace)

    def bad_rollback(conn, iid, fid):
        raise _sq3.OperationalError("database is locked")
    monkeypatch.setattr(issue_file.tracker, "delete_file", bad_rollback)
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    code, body, loc = issue_file_view.handle_upload(
        iid, {"token": ["t"]}, [{"name": "file", "filename": "x.txt",
                                 "data": b"X"}])
    assert code == 200 and not loc
    assert "남았을 수 있다" in body
    assert "아무것도 바뀌지 않았다" not in body


def test_prompt_block_escapes_single_quote_in_name():
    conn = _conn()
    iid = _mk(conn)
    conn.close()
    out = issue_file_view.prompt_block(iid, [{"id": 1, "name": "John's log.txt",
                                         "bytes": 10}])
    assert "curl -s -o 'John'\\''s log.txt'" in out


def test_download_headers_encode_slash_in_rfc5987():
    hs = dict(issue_file_view.download_headers({"name": "a/b.txt"}, 1))
    assert "filename*=UTF-8''a%2Fb.txt" in hs["Content-Disposition"]


def test_unified_search_id_match_is_exact():
    """"7" 이 id 70·17 에 제목급으로 걸리면 번호 검색이 소음이 된다 — 번호는
    정확히 같을 때만 셈한다(제목·본문 substring 은 종전대로)."""
    conn = _conn()
    first = _mk(conn, "알파")            # id 1
    for _ in range(11):
        _mk(conn, "베타")                # id 2..12
    conn.close()
    sync_index(["tracker"])
    hits1 = search.search_all("1")["이슈"]
    assert [h["href"] for h in hits1] == [f"/issues/{first}"]
    hits12 = search.search_all("12")["이슈"]
    assert [h["href"] for h in hits12] == ["/issues/12"]


def test_merge_call_over_limit_gets_plain_413(monkeypatch):
    """CLI 평문 계약 경로가 413 에서 HTML 을 받으면 셸 출력에 태그가 찍힌다."""
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    big = b"x" * (console.MAX_POST_BYTES + 1)
    with LiveConsole() as c:
        req = urllib.request.Request(
            c.base + "/issues/merge?srcs=1,2&title=t", data=big,
            method="POST", headers={"X-Watchdog-Token": "tok"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                code, body = r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            code, body = e.code, e.read().decode()
    assert code == 413
    assert "<!doctype" not in body.lower() and "상한" in body
