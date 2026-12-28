"""관제소 개선사항 9건(이슈 #70) — 항목별 계약.

파일 하나에 모은 이유: 한 판의 두 기능이 서로를 깨는데 둘 다 초록일 수 있다
(#68 브리프 durable) — 목록 재편(1·7)과 PIN(8), 병합(3)과 계보처럼 같은
데이터를 건드리는 항목들을 함께 지나는 그물을 같은 자리에 둔다."""
import io
import urllib.request

import issue_file
import issue_file_view
import issues
import prompt_pieces
import search
import tracker
import ui
from helpers import LiveConsole, css_rule as _rule, sync_index

# 「완료」 줄의 여는 마커(이슈 #2344 판단 35 — 완료 접이 카드를 갈음했다).
# class 까지 잡아야 미결 카드가 아닌 그 줄 하나만 문다.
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


# ── 항목 2: 세션 행 발사 옵션 표기 ──────────────────────────────────────

def test_session_row_shows_stamped_options():
    conn = _conn()
    iid = _mk(conn)
    tracker.add_session(conn, iid, "i1x1", "", "abcd1234", auto_next=1,
                        ctx_max=60, model="opus", effort="high",
                        skip_perms=1, notify=1)
    conn.close()
    _code, html = issues.render_issue_detail("tok", iid)
    assert "opus" in html and "effort high" in html and "맥락 60%" in html
    assert "알림" in html and '· <b class="danger">권한 확인 생략</b></span>' in html and "⚠권한생략" not in html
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


def test_old_merge_launch_address_is_410_and_never_launches(monkeypatch):
    """고른 것 합치기 화면은 걷었다(이슈 #20619). 켜 둔 옛 탭의 폼은 세션을 띄우지 않고 아무것도 안 바꾼다."""
    import console
    import dispatch
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    calls = []
    monkeypatch.setattr(dispatch, "run_claude",
                        lambda prompt, seq, **kw: (calls.append(prompt)
                                                   or ("lbl", 0, "ok")))
    conn = _conn()
    a, b = _two(conn)
    before = [dict(tracker.get(conn, i)) for i in (a, b)]
    conn.close()
    with LiveConsole() as c:
        code, _loc, _body = c.post("/issues/merge-launch",
                                   {"merge_ids": [str(a), str(b)]}, token="tok")
    assert code == 410 and calls == []
    conn = _conn()
    assert [dict(tracker.get(conn, i)) for i in (a, b)] == before
    assert not any("[병합 발사]" in e["text"] for e in tracker.logs(conn, a))
    conn.close()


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
    assert "첨부 파일" in after and "watchdog fetch" in prompt_pieces.fill_machine(after)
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
    assert "/watchdog fetch '/issues/%d/file/1' --out 'John'\\''s log.txt'" % iid in prompt_pieces.fill_machine(out)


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
