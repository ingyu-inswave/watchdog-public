"""첨부 설명 한 줄(이슈 #1288).

폰 사진(`20260916_114747.jpg`)·`report.md` 처럼 이름만으론 무슨 파일인지 모른다.
그물이 재는 것: 올릴 때 적은 설명이 파일마다 제자리에 붙는가, 나중에 고칠 수
있는가(남의 이슈 첨부는 못 고친다), 설명이 네 자리(첨부 카드·회차 증적 상자·
이슈 요약·발사 프롬프트)에 보이는가, 설명이 없는 첨부는 **종전 그대로**인가.
"""
import os
import re
import urllib.error

import console
import issue_file
import issue_file_view
import issue_summary
import project_file
import prompt_pieces
import tracker
import verdict
from helpers import LiveConsole


def _issue(title="첨부 설명"):
    conn = tracker.connect()
    try:
        return tracker.create(conn, title, size="M")
    finally:
        conn.close()


def _files(iid):
    conn = tracker.connect()
    try:
        return tracker.files_for(conn, iid)
    finally:
        conn.close()


# ── 저장 ──────────────────────────────────────────────────────────────────

def test_note_clean_folds_lines_and_caps():
    """줄바꿈이 남으면 발사 프롬프트의 `- 설명 — 이름` 한 줄이 둘로 갈라진다."""
    assert tracker.note_clean("  회의\n화이트보드\t사진 ") == "회의 화이트보드 사진"
    assert len(tracker.note_clean("가" * 500)) == tracker.FILE_NOTE_MAX
    assert tracker.note_clean(None) == ""


def test_old_rows_have_empty_note():
    iid = _issue()
    conn = tracker.connect()
    try:
        tracker.add_file(conn, iid, "a.txt", 1)
    finally:
        conn.close()
    assert _files(iid)[0]["note"] == ""


def test_set_note_is_scoped_to_its_issue():
    """남의 이슈 번호로 fid 를 찔러도 그 첨부는 안 바뀐다(get_file 과 같은 경계)."""
    a, b = _issue("A"), _issue("B")
    conn = tracker.connect()
    try:
        fid = tracker.add_file(conn, a, "a.txt", 1, "원래 설명")
        assert tracker.set_file_note(conn, b, fid, "남이 고침") is False
        assert tracker.set_file_note(conn, a, fid, "고친 설명") is True
    finally:
        conn.close()
    assert _files(a)[0]["note"] == "고친 설명"


# ── 올릴 때 설명 짝짓기 ───────────────────────────────────────────────────

def test_upload_notes_pairs_in_order_when_counts_match():
    assert issue_file.upload_notes({"note": ["가", "", "다"]}, 3) == ["가", "", "다"]


def test_upload_notes_one_field_goes_to_every_file():
    """JS 없이 여러 파일을 고르면 칸이 하나뿐이다 — 증적 체크박스처럼 이번 제출 전부에 붙는다."""
    assert issue_file.upload_notes({"note": ["회의 사진"]}, 3) == ["회의 사진"] * 3
    assert issue_file.upload_notes({}, 2) == ["", ""]


def test_handle_upload_stores_each_note():
    iid = _issue()
    files = [{"name": "file", "filename": "20260916_114747.jpg", "data": b"x"},
             {"name": "file", "filename": "report.md", "data": b"y"}]
    code, _body, loc = issue_file_view.handle_upload(
        iid, {"note": ["화이트보드 사진", "1차 조사 메모"]}, files)
    assert (code, loc) == (200, f"/issues/{iid}")
    got = {r["name"]: r["note"] for r in _files(iid)}
    assert got == {"20260916_114747.jpg": "화이트보드 사진", "report.md": "1차 조사 메모"}


def test_upload_form_has_note_field_and_per_file_script():
    html = issue_file_view.render_card("tok", 7, [])
    form = html[html.index('<form class="upload-form"'):html.index("</form>")]
    assert re.search(r'<input type="text" name="note" class="fnote-one"', form)
    assert '<div class="fnote-each"></div>' in form
    # 여러 파일이면 한 칸을 끄고(disabled 라 안 실린다) 파일마다 칸을 세운다
    assert "one.disabled" in issue_file_view.NOTE_JS and "e.formData.append('note',x.value)" in issue_file_view.NOTE_JS


# ── 화면 ──────────────────────────────────────────────────────────────────

def _row(note=""):
    return {"id": 5, "name": "20260916_114747.jpg", "bytes": 2048,
            "created": "2026-10-26T10:00:00", "evidence": 1, "note": note}


def _part(html, cls):
    return re.search(rf'<span class="{cls}">(.*?)</span></a>' if cls == "att-m" else rf'<span class="{cls}">(.*?)</span>', html).group(1)


def test_card_shows_note_as_title_and_name_below():
    html = issue_file_view.render_card("tok", 7, [_row("화이트보드 사진")])
    name, meta = _part(html, "att-n"), _part(html, "att-m")
    assert "화이트보드 사진" in name and "20260916_114747.jpg" not in name
    assert meta.startswith("20260916_114747.jpg · ") and "2KB" in meta and "증적" in meta
    assert 'action="/issues/7/file/5/note"' in html
    assert 'value="화이트보드 사진"' in html and "설명 고치기" in html
    assert 'id="file5"' in html


def test_card_without_note_keeps_name_as_title():
    html = issue_file_view.render_card("tok", 7, [_row()])
    assert "20260916_114747.jpg" in _part(html, "att-n")
    assert "20260916_114747.jpg" not in _part(html, "att-m")


def test_name_is_the_download_link():
    html = issue_file_view.render_card("tok", 7, [_row()])
    assert re.search(r'<a class="att-t" href="/issues/7/file/5" download><span class="att-n">', html)


def test_note_panel_opens_under_its_row_without_script():
    """⋯ 의 「설명 고치기」는 `#fnote-<id>` 링크이고 그 칸은 행 바로 다음 형제다 — `:target` 이 편다."""
    html = issue_file_view.render_card("tok", 7, [_row()])
    assert '<a class="mi" href="#fnote-5">' in html
    assert re.search(r'</details></div><form class="att-note" id="fnote-5" action="/issues/7/file/5/note" method="post" data-draft="file-note:7:5">', html)
    css = open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "web", "idinfo.css"), encoding="utf-8").read()
    assert ".att-note{display:none" in css and ".att-note:target{display:flex}" in css


def test_fourth_attachment_folds():
    rows = [dict(_row(), id=i, name=f"f{i}.txt") for i in (9, 8, 7, 6, 5)]     # 새것부터(`tracker.files_for`)
    html = issue_file_view.render_card("tok", 7, rows)
    # 접이 안에 폼이 있어도 펴 둔 동안 화면이 스스로 바뀌고(`data-fresh-ok`), 다시 받아도 펴 둔 채다. 치던 설명은 고친 값 판정이 붙잡는다
    head, fold = html.split('<details class="ifo" data-keep-tab="att-more" data-fresh-ok>', 1)
    assert all(f'id="file{i}"' in head for i in (9, 8, 7)) and 'id="file6"' not in head
    assert "이전 첨부 2" in fold and 'id="file6"' in fold and 'id="file5"' in fold
    assert "이전 첨부" not in issue_file_view.render_card("tok", 7, rows[:3])
    assert '<span class="c">5</span>' in head


def test_empty_box_is_head_and_upload_only_and_alert_leads():
    html = issue_file_view.render_card("tok", 7, [], alert='<div class="alert">못 올림</div>')
    assert html.startswith('<section class="card isec" id="files" aria-labelledby="h-files"><div class="alert">')
    assert '<details class="upw">' in html and 'class="att"' not in html and '<span class="c">' not in html


def test_note_is_escaped():
    html = issue_file_view.render_card("tok", 7, [_row('<b>"x"</b>')])
    assert "<b>" not in _part(html, "att-n")


def test_evidence_box_shows_note_without_edit():
    html = verdict._evidence_html(7, [_row("빌드 출력")])
    assert "빌드 출력" in html and "20260916_114747.jpg" in html
    assert "/note" not in html and "설명 고치기" not in html


def test_summary_line_carries_note():
    assert issue_summary._file_label(_row("화이트보드 사진")) == "화이트보드 사진 — 20260916_114747.jpg"
    assert issue_summary._file_label(_row()) == "20260916_114747.jpg"


# ── 발사 프롬프트 ─────────────────────────────────────────────────────────

def test_prompt_without_note_is_byte_identical():
    r = _row()
    out = prompt_pieces.fill_machine(issue_file_view.prompt_block(7, [r]))
    assert "\n- 20260916_114747.jpg (2KB) → " in out and " --out '20260916_114747.jpg'\n" in out


def test_prompt_with_note_leads_with_it():
    out = prompt_pieces.fill_machine(issue_file_view.prompt_block(7, [_row("화이트보드 사진")]))
    assert "\n- 화이트보드 사진 — 20260916_114747.jpg (2KB) → " in out and " --out '20260916_114747.jpg'\n" in out


def test_prompt_note_placeholder_is_protected():
    """설명은 사람 글이다 — 그 속 `{wd_bin}` 을 실행기가 채우면 안 된다."""
    out = issue_file_view.prompt_block(7, [_row("{wd_bin} 경로 캡처")])
    assert "{{wd_bin}} 경로 캡처 — " in out


# ── 라우트(진짜 소켓) ─────────────────────────────────────────────────────

def test_parse_paths_accept_note_but_get_does_not_download_it():
    assert console.parse_file_path("/issues/3/file/9/note") == (3, 9, "note")
    assert console.file_view_ids("/issues/3/file/9/note") == (None, None)
    assert console.parse_project_file_path("/projects/pj/file/9/note") == ("pj", 9, "note")
    assert console.project_file_view_ids("/projects/pj/file/9/note") == (None, None)


def test_note_route_saves_and_redirects(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    iid = _issue()
    conn = tracker.connect()
    try:
        fid = tracker.add_file(conn, iid, "report.md", 1)
    finally:
        conn.close()
    with LiveConsole() as c:
        code, loc, _ = c.post(f"/issues/{iid}/file/{fid}/note", {"note": "1차 조사 메모"},
                              token="wrong")
        assert code == 403
        code, loc, _ = c.post(f"/issues/{iid}/file/{fid}/note", {"note": "1차 조사 메모"},
                              token="tok")
    assert code == 302 and loc.endswith(f"/issues/{iid}#file{fid}")
    assert _files(iid)[0]["note"] == "1차 조사 메모"


def test_multipart_upload_route_pairs_notes_with_files(monkeypatch):
    """진짜 소켓으로 파일 둘 + 설명 둘(하나는 빈 값)을 보낸다 — 파서가 빈 값을 버리게
    바뀌면 설명이 한 칸씩 밀려 엉뚱한 파일에 붙는다. 그 계약을 여기서 고정한다."""
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    iid = _issue()
    b = "----WebKitFormBoundary1288"
    parts = [("token", None, b"tok"), ("file", "a.jpg", b"1"), ("file", "b.log", b"22"),
             ("note", None, "".encode()), ("note", None, "빌드 로그".encode())]
    body = b"".join(
        (f'--{b}\r\nContent-Disposition: form-data; name="{n}"'
         + (f'; filename="{fn}"\r\nContent-Type: application/octet-stream' if fn else "")
         + "\r\n\r\n").encode() + data + b"\r\n" for n, fn, data in parts) + f"--{b}--\r\n".encode()
    import urllib.request
    with LiveConsole() as c:
        req = urllib.request.Request(c.base + f"/issues/{iid}/file", data=body, method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={b}"})

        class _NR(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **kw):
                return None
        try:
            urllib.request.build_opener(_NR).open(req, timeout=10)
        except urllib.error.HTTPError as e:
            assert e.code == 302, e.code
    assert {r["name"]: r["note"] for r in _files(iid)} == {"a.jpg": "", "b.log": "빌드 로그"}


def test_project_note_upload_route_and_prompt(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    conn = tracker.connect()
    try:
        pid = tracker.project_create(conn, "pj", "프젝")
    finally:
        conn.close()
    code, _b, loc = project_file.handle_upload(
        "pj", {"note": ["KB 일정표 사진"]},
        [{"name": "file", "filename": "20261026_142904.jpg", "data": b"z"}])
    assert (code, loc) == (200, "/projects/pj")
    conn = tracker.connect()
    try:
        rows = tracker.project_files_for(conn, pid)
    finally:
        conn.close()
    assert rows[0]["note"] == "KB 일정표 사진"
    assert "\n- KB 일정표 사진 — 20261026_142904.jpg (" in project_file.prompt_block("pj", rows)
    html = project_file.render_card("tok", "pj", rows)
    assert f'action="/projects/pj/file/{rows[0]["id"]}/note"' in html
    assert 'name="note"' in html.split('enctype="multipart/form-data"', 1)[1]
    with LiveConsole() as c:
        code, loc, _ = c.post(f"/projects/pj/file/{rows[0]['id']}/note", {"note": ""},
                              token="tok")
    assert code == 302 and loc.endswith(f"/projects/pj#file{rows[0]['id']}")
    conn = tracker.connect()
    try:
        assert tracker.project_files_for(conn, pid)[0]["note"] == ""
    finally:
        conn.close()
