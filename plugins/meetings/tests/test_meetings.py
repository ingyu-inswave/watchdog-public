"""meetings 저장 계층 — 왕복·id 검증·정렬 + 액션 아이템 이슈화."""
import json
import os
import re
import shutil
import sqlite3
import subprocess

import pytest

import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))   # 핵심 — 플러그인→핵심 import 는 허용

import config
import meetings
import picks
import tracker


def _use_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path))


def test_create_meeting_roundtrip(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취 본문입니다", "주간 스크럼", "file",
                                  orig_name="회의.txt", orig_encoding="euc-kr")
    assert meetings.ID_RE.match(mid)
    assert meetings.read_text(mid, "raw.txt") == "녹취 본문입니다"
    meta = meetings.load_meta(mid)
    assert meta["title"] == "주간 스크럼"
    assert meta["source"] == "file"
    assert meta["orig_encoding"] == "euc-kr"
    assert meta["status"] == "처리중"


def test_create_meeting_empty_title_defaults(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "", "paste")
    assert meetings.load_meta(mid)["title"] == "회의록"


def test_create_meeting_same_second_no_overwrite(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings.time, "localtime", lambda: (2026, 8, 10, 12, 0, 0, 6, 222, 0))
    a = meetings.create_meeting("본문 A", "t", "paste")
    b = meetings.create_meeting("본문 B", "t", "paste")
    assert a != b
    assert meetings.read_text(a, "raw.txt") == "본문 A"
    assert meetings.read_text(b, "raw.txt") == "본문 B"


def test_load_meta_rejects_path_traversal(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    assert meetings.load_meta("../../etc") is None
    assert meetings.load_meta("") is None
    assert meetings.load_meta(None) is None


def test_id_re_rejects_trailing_newline():
    """ID_RE는 \\Z로 끝나야 — 개행 후행을 차단한다."""
    # `$` 는 trailing newline 을 허용한다(re 시맨틱) — \Z 핀. load_meta 경유는
    # 디렉터리 부재 OSError 로도 None 이 나와 가짜 그물이었다(재리뷰 실측).
    assert meetings.ID_RE.match("20260810-103209\n") is None
    assert meetings.ID_RE.match("20260810-103209") is not None


def test_read_text_rejects_arbitrary_name(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    assert meetings.read_text(mid, "meta.json") is None
    assert meetings.read_text(mid, "../token") is None


def test_list_meetings_sorted_desc(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    os.makedirs(tmp_path / "20260809-100000")
    (tmp_path / "20260809-100000" / "meta.json").write_text(
        json.dumps({"title": "옛날", "created": "2026-08-09 10:00",
                    "source": "paste", "status": "완료"}), encoding="utf-8")
    os.makedirs(tmp_path / "20260810-090000")
    (tmp_path / "20260810-090000" / "meta.json").write_text(
        json.dumps({"title": "최근", "created": "2026-08-10 09:00",
                    "source": "file", "status": "처리중"}), encoding="utf-8")
    items = meetings.list_meetings()
    assert [m["title"] for m in items] == ["최근", "옛날"]
    assert items[0]["id"] == "20260810-090000"


def test_list_meetings_empty_dir_ok(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path / "none")
    assert meetings.list_meetings() == []


def test_launch_builds_prompt_and_dispatches(monkeypatch, tmp_path):
    from helpers import launch_from_registry
    _use_tmp(monkeypatch, tmp_path)
    (tmp_path / "repo").mkdir()
    conn = tracker.connect()
    launch_from_registry(monkeypatch, conn, tmp_path / "repo")   # 등록 저장소가 있어도 그리로 가지 않는다
    conn.close()
    import config
    cwd = config.NEUTRAL_DIR                  # 저장소 없는 세션 — 중립 작업 폴더(이슈 #20179)
    mid = meetings.create_meeting("녹취", "주간 스크럼", "file")
    calls = []
    def mock_run_claude(prompt, seq, cwd="~", model=None, once=False, effort=None, picked=None, allow=None, shut=None):
        calls.append((prompt, cwd, model, once))
        return ("s", 0, "")
    monkeypatch.setattr(meetings.dispatch, "run_claude", mock_run_claude)
    assert meetings.launch(mid) == ("s", 0, "")
    assert len(calls) == 1
    p, captured_cwd, model, once = calls[0]
    assert captured_cwd == cwd, f"Expected cwd={cwd!r} but got {captured_cwd!r}"
    assert model == "opus" and once is True   # 기본 모델(Fable) 회피 + 세션 잔류 방지
    assert f"meeting-done {mid}" in p         # 끝 명령 — 알림은 콘솔이 짓는다(이슈 #20788)
    assert "raw.txt" in p and "notes.md" in p
    assert "주간 스크럼" in p
    assert "meeting-notes.md" in p            # 정리 원칙 참조
    assert "mail" in p.lower()                # 메일 금지 지시


def test_launch_refused_without_neutral_folder_trust(monkeypatch, tmp_path):
    """저장소 없는 세션이라 중립 작업 폴더에서 뜬다(이슈 #20179) — 거기서 못 띄우면 띄우지 않고 그 사유를 `run_claude` 실패
    튜플 꼴로 돌려준다(이슈 #1155)."""
    import helpers
    import repos
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)   # 등록 0 인 임시 DB 를 그대로 본다
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취", "주간 스크럼", "file")
    calls = []
    monkeypatch.setattr(meetings.dispatch, "run_claude", lambda *a, **kw: calls.append(1) or ("s", 0, ""))
    name, rc, out = meetings.launch(mid)
    assert (name, rc, calls) == ("", 1, [])
    assert out.startswith("중립 작업 폴더의 폴더 신뢰가 없다")
    assert meetings.load_meta(mid)["run"]["rc"] == 1     # 실패도 발사 결과로 남는다(이슈 #801)


def test_launch_sanitizes_title_quotes(monkeypatch, tmp_path):
    """제목의 쌍따옴표는 알림 명령줄을 깨뜨린다 — 제거해야 한다."""
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취", '공지 "긴급" 회의', "file")
    calls = []
    def mock_run_claude(prompt, seq, cwd="~", **kw):
        calls.append(prompt)
        return ("s", 0, "")
    monkeypatch.setattr(meetings.dispatch, "run_claude", mock_run_claude)
    meetings.launch(mid)
    p = calls[0]
    # 원래 제목(따옴표 포함)은 없어야 함 — 제거되어야 한다
    assert '공지 "긴급" 회의' not in p
    # 정제된 제목(따옴표 제거)은 있어야 함
    assert "공지 긴급 회의" in p


def test_launch_invalid_id_none_no_dispatch(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings.dispatch, "run_claude",
                        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("호출되면 안 됨")))
    assert meetings.launch("../../etc") is None


def test_handle_upload_creates_and_launches(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    launched = []
    monkeypatch.setattr(meetings, "launch", lambda mid: launched.append(mid) or ("s", 0, ""))
    code, _, loc = meetings.handle_upload({
        "text": ["녹취 본문"], "title": ["킥오프"], "source": ["file"],
        "orig_name": ["a.txt"], "orig_encoding": ["utf-16le"]})
    assert code == 302
    mid = loc.split("/")[-1]
    assert launched == [mid]
    assert meetings.load_meta(mid)["orig_encoding"] == "utf-16le"


def test_handle_upload_empty_text_400_no_store(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "launch",
                        lambda mid: (_ for _ in ()).throw(AssertionError("호출되면 안 됨")))
    code, body, loc = meetings.handle_upload({"text": ["   "]})
    assert code == 400 and loc is None
    assert meetings.list_meetings() == []


def test_handle_upload_returns_302_despite_launch_exception(monkeypatch, tmp_path):
    """launch() 예외 발생해도 302 + 회의록 저장 — 재정리 버튼으로 복구 가능."""
    _use_tmp(monkeypatch, tmp_path)
    def raise_error(mid):
        raise RuntimeError("dispatch timeout")
    monkeypatch.setattr(meetings, "launch", raise_error)
    code, _, loc = meetings.handle_upload({
        "text": ["녹취"], "title": ["킥오프"], "source": ["paste"]})
    # 302 반환 + 위치 정보 있음
    assert code == 302
    mid = loc.split("/")[-1]
    # 회의록은 저장되어 있음
    assert meetings.load_meta(mid) is not None
    assert meetings.read_text(mid, "raw.txt") == "녹취"


def test_handle_rerun_resets_status_and_relaunches(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취", "t", "paste")
    meta = meetings.load_meta(mid)
    meta["status"] = "완료"
    meetings._write_meta(mid, meta)
    launched = []
    monkeypatch.setattr(meetings, "launch", lambda m: launched.append(m) or ("s", 0, ""))
    code, _, loc = meetings.handle_rerun(mid)
    assert code == 302 and loc == f"/meetings/{mid}"
    assert launched == [mid]
    assert meetings.load_meta(mid)["status"] == "처리중"


def test_handle_rerun_unknown_404(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    code, _, loc = meetings.handle_rerun("20990101-000000")
    assert code == 404 and loc is None


def test_handle_rerun_returns_302_despite_launch_exception(monkeypatch, tmp_path):
    """재발사 중 launch() 예외 발생해도 302 + status 처리중 유지."""
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취", "t", "paste")
    meta = meetings.load_meta(mid)
    meta["status"] = "완료"
    meetings._write_meta(mid, meta)
    def raise_error(m):
        raise RuntimeError("dispatch timeout")
    monkeypatch.setattr(meetings, "launch", raise_error)
    code, _, loc = meetings.handle_rerun(mid)
    # 302 반환 + 위치 정보 있음
    assert code == 302 and loc == f"/meetings/{mid}"
    # status는 처리중으로 전환됨 (재발사 시도는 됐으니)
    assert meetings.load_meta(mid)["status"] == "처리중"


def test_list_page_has_form_and_items(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "킥오프", "file")
    html = meetings.render_list_page("tok-1", upload=True)      # 폼은 찾아 들어왔을 때 편 채로 선다(이슈 #2310)
    assert 'action="/meetings/upload"' in html
    assert 'name="text"' in html and 'type="file"' in html
    assert 'value="tok-1"' in html            # hidden 토큰
    assert f"/meetings/{mid}" in html and "킥오프" in html
    assert "정리 중" in html
    assert "TextDecoder" in html              # 브라우저측 디코드 JS 탑재


def test_list_page_escapes_title(monkeypatch, tmp_path):
    # red-able: 제목의 <script> 가 그대로 나가면 실패해야 한다
    _use_tmp(monkeypatch, tmp_path)
    meetings.create_meeting("본문", "<script>x</script>", "paste")
    html = meetings.render_list_page("t")
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html


def test_detail_escapes_raw_and_renders_notes(monkeypatch, tmp_path):
    # red-able: STT 원문의 <script> 이스케이프 + notes 는 md 렌더(escape-first)
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("원문 <script>alert(1)</script>", "t", "paste")
    import os as _os
    with open(_os.path.join(str(tmp_path), mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("## 안건\n- <img src=x onerror=y> 결정")
    code, html = meetings.render_detail_page(mid, "tok")
    assert code == 200
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "<img src=x" not in html
    assert f'action="/meetings/{mid}/rerun"' in html


def test_detail_processing_auto_refresh_done_static(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _, html = meetings.render_detail_page(mid, "tok")
    assert 'http-equiv="refresh"' in html      # 처리중 — 자동 갱신
    meta = meetings.load_meta(mid)
    meta["status"] = "완료"
    meetings._write_meta(mid, meta)
    _, html = meetings.render_detail_page(mid, "tok")
    assert 'http-equiv="refresh"' not in html  # 완료 — 갱신 없음


def test_detail_unknown_404(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    code, _ = meetings.render_detail_page("20990101-000000", "tok")
    assert code == 404
    code, _ = meetings.render_detail_page("../../etc", "tok")
    assert code == 404


def test_handle_delete_removes_meeting(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "지울회의", "paste")
    code, _, loc = meetings.handle_delete(mid)
    assert code == 302 and loc == "/meetings"
    assert meetings.load_meta(mid) is None
    assert not (tmp_path / mid).exists()


def test_handle_delete_unknown_404_and_no_side_effect(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    keep = meetings.create_meeting("남을 회의", "생존", "paste")
    code, _, loc = meetings.handle_delete("20990101-000000")
    assert code == 404 and loc is None
    # 경로 조작 시도도 load_meta 의 ID_RE 게이트에서 404 — rmtree 에 도달 불가
    code, _, _ = meetings.handle_delete("../../etc")
    assert code == 404
    assert meetings.load_meta(keep) is not None


def test_detail_page_has_delete_button_with_confirm(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _, html = meetings.render_detail_page(mid, "tok")
    assert f'action="/meetings/{mid}/delete"' in html
    assert "confirm(" in html


# --- 화자 식별 통합 (speakers.json·명명·갤러리) ---

def _make_speakers(tmp_path, mid, clusters, status="ok"):
    p = os.path.join(str(tmp_path), mid, "speakers.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"status": status, "clusters": clusters}, f, ensure_ascii=False)


def test_name_speaker_registers_gallery(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "gallery.json"))
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 3, "minutes": 5.0, "name": None, "score": 0.4,
         "suspect_merge": False, "emb": [1.0, 0.0], "quotes": [], "turns": []}])
    code, _, loc = meetings.handle_name_speaker(
        mid, {"name": ["본부장"], "cid": ["3"]})
    assert code == 302 and loc == f"/meetings/{mid}#spk"
    with open(str(tmp_path / "gallery.json"), encoding="utf-8") as f:
        g = json.load(f)
    assert g["본부장"]["n"] == 1 and g["본부장"]["emb"] == [1.0, 0.0]
    assert meetings.load_speakers(mid)["clusters"][0]["name"] == "본부장"


def test_name_speaker_rejects_suspect_merge(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "gallery.json"))
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 1, "minutes": 5.0, "name": None, "score": 0.4,
         "suspect_merge": True, "emb": [1.0, 0.0], "quotes": [], "turns": []}])
    code, _, loc = meetings.handle_name_speaker(mid, {"name": ["나"], "cid": ["1"]})
    assert code == 400 and loc is None
    assert not os.path.exists(str(tmp_path / "gallery.json"))


def test_name_speaker_gallery_weighted_merge(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "gallery.json"))
    meetings._gallery_add("나", [1.0, 0.0])
    meetings._gallery_add("나", [0.0, 1.0])
    with open(str(tmp_path / "gallery.json"), encoding="utf-8") as f:
        g = json.load(f)
    assert g["나"]["n"] == 2
    assert abs(g["나"]["emb"][0] - 0.5) < 1e-9


def test_name_speaker_missing_speakers_404(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    code, _, loc = meetings.handle_name_speaker(mid, {"name": ["x"], "cid": ["1"]})
    assert code == 404 and loc is None


def test_detail_page_speakers_card(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 12.3, "name": "본부장", "score": 0.93,
         "suspect_merge": False, "emb": [1.0], "quotes": [], "turns": []},
        {"cid": 2, "minutes": 3.0, "name": None, "score": 0.5,
         "suspect_merge": False, "emb": [0.0],
         "quotes": [[62, "발언 <예시>"]], "turns": []}])
    code, body = meetings.render_detail_page(mid, "tok")
    assert code == 200
    assert "본부장" in body and "익명 화자1" in body
    assert "&lt;예시&gt;" in body          # 발췌 이스케이프
    assert f"/meetings/{mid}/speakers/name" in body


def test_detail_page_no_audio_note(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [], status="no-audio")
    code, body = meetings.render_detail_page(mid, "tok")
    assert code == 200 and "화자 식별 생략" in body


# --- 회의 구분 마킹 (주제·참석자) ---

def test_list_shows_subject_and_attendees(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "260810_회의", "paste")
    meta = meetings.load_meta(mid)
    meta["subject"] = "덤프 분석 대응"
    meetings._write_meta(mid, meta)
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": "박영희 본부장", "score": 0.9,
         "suspect_merge": False, "emb": [1.0], "quotes": [], "turns": []},
        {"cid": 1, "minutes": 2.0, "name": None, "score": 0.3,
         "suspect_merge": False, "emb": [0.0], "quotes": [], "turns": []}])
    body = meetings.render_list_page("tok")
    assert "덤프 분석 대응" in body
    assert " · 박영희 본부장 외 1</div>" in body      # 첫 실명 한 명과 나머지 수(익명까지) — 이슈 #2310


def test_subject_falls_back_to_notes_heading(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w",
              encoding="utf-8") as f:
        f.write("# 서버 구성 논의 회의록\n\n내용")
    assert meetings._subject_of(mid, meetings.load_meta(mid)) == "서버 구성 논의 회의록"


def test_subject_empty_when_nothing(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    assert meetings._subject_of(mid, meetings.load_meta(mid)) == ""
    body = meetings.render_list_page("tok")
    assert "push_pin" not in body


# --- 화자 매칭 원문·청취 클립 ---

def test_attributed_raw_matches_by_overlap(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting(
        "00:00\n첫 발언입니다\n\n00:10\n둘째 발언\n\n01:00\n주인 없는 발언", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 1.0, "name": "박영희 본부장", "score": 0.9,
         "suspect_merge": False, "emb": [1.0], "quotes": [],
         "turns": [[0.0, 9.0]]},
        {"cid": 1, "minutes": 1.0, "name": None, "score": 0.3,
         "suspect_merge": False, "emb": [0.0], "quotes": [],
         "turns": [[10.0, 20.0]]}])
    html = meetings._attributed_raw_html(mid)
    assert "<b>박영희 본부장</b>" in html.split("둘째")[0]
    assert "<b>익명 화자1</b>" in html
    # 60초 블록은 어느 turn 과도 안 겹침 → 이름 없음 (<p 는 id 앵커가 붙는다)
    tail = html.split("주인 없는")[0].rsplit("<p", 1)[-1]
    assert "<b>" not in tail


def test_attributed_raw_none_without_speakers(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("00:00\n본문", "t", "paste")
    assert meetings._attributed_raw_html(mid) is None


def test_read_clip_validates_name(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    with open(os.path.join(str(tmp_path), mid, "spkclip3_0.wav"), "wb") as f:
        f.write(b"RIFFdata")
    assert meetings.read_clip(mid, "spkclip3_0.wav") == b"RIFFdata"
    assert meetings.read_clip(mid, "../token") is None
    assert meetings.read_clip(mid, "meta.json") is None
    assert meetings.read_clip("../../etc", "spkclip3_0.wav") is None


def test_detail_anonymous_row_has_audio(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 2, "minutes": 3.0, "name": None, "score": 0.5,
         "suspect_merge": False, "emb": [0.0], "quotes": [],
         "clips": ["spkclip2_0.wav"], "turns": []}])
    code, body = meetings.render_detail_page(mid, "tok")
    assert code == 200
    assert f'src="/meetings/{mid}/clip/spkclip2_0.wav"' in body


# --- 화자 정정 (오입력·오식별) ---

def test_correct_registered_name_moves_gallery(monkeypatch, tmp_path):
    """오입력 정정 — 수동 등록분은 옛 이름에서 빼고 새 이름에 넣는다."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": None, "score": 0.4,
         "suspect_merge": False, "emb": [1.0, 0.0], "quotes": [], "turns": []}])
    meetings.handle_name_speaker(mid, {"name": ["한지운 프로"], "cid": ["0"]})  # 오타 등록
    code, _, _ = meetings.handle_name_speaker(mid, {"name": ["한지훈 프로"], "cid": ["0"]})
    assert code == 302
    with open(str(tmp_path / "g.json"), encoding="utf-8") as f:
        g = json.load(f)
    assert "한지운 프로" not in g              # 기여 1건뿐이었으므로 삭제
    assert g["한지훈 프로"]["n"] == 1
    sp = meetings.load_speakers(mid)
    assert sp["clusters"][0]["name"] == "한지훈 프로"
    assert sp["clusters"][0]["registered"] is True


def test_correct_auto_match_no_subtract(monkeypatch, tmp_path):
    """오식별 정정 — 자동 매칭(registered 아님)은 갤러리에서 뺄 게 없다."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))
    meetings._gallery_add("박영희 본부장", [0.0, 1.0])          # 기존 갤러리
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": "박영희 본부장", "score": 0.85,
         "suspect_merge": False, "emb": [1.0, 0.0], "quotes": [], "turns": []}])
    meetings.handle_name_speaker(mid, {"name": ["정민호 PO"], "cid": ["0"]})
    with open(str(tmp_path / "g.json"), encoding="utf-8") as f:
        g = json.load(f)
    assert g["박영희 본부장"]["n"] == 1        # 그대로 (자동 매칭은 미등록이었음)
    assert g["정민호 PO"]["n"] == 1            # 정정 등록
    assert meetings.load_speakers(mid)["clusters"][0]["name"] == "정민호 PO"


def test_correct_to_anonymous(monkeypatch, tmp_path):
    """빈 이름 제출 = 익명 전환. 수동 등록분이었다면 갤러리에서도 뺀다."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": None, "score": 0.4,
         "suspect_merge": False, "emb": [1.0, 0.0], "quotes": [], "turns": []}])
    meetings.handle_name_speaker(mid, {"name": ["외부인"], "cid": ["0"]})
    code, _, _ = meetings.handle_name_speaker(mid, {"name": [""], "cid": ["0"]})
    assert code == 302
    with open(str(tmp_path / "g.json"), encoding="utf-8") as f:
        g = json.load(f)
    assert "외부인" not in g
    sp = meetings.load_speakers(mid)
    assert sp["clusters"][0]["name"] is None
    assert sp["clusters"][0]["registered"] is False


def test_empty_name_on_unnamed_is_400(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": None, "score": 0.4,
         "suspect_merge": False, "emb": [1.0], "quotes": [], "turns": []}])
    code, _, _ = meetings.handle_name_speaker(mid, {"name": [""], "cid": ["0"]})
    assert code == 400


def test_gallery_subtract_weighted(monkeypatch, tmp_path):
    """n>1 기여자는 가중평균 역산으로 뺀다."""
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))
    meetings._gallery_add("나", [1.0, 0.0])
    meetings._gallery_add("나", [0.0, 1.0])   # 평균 [0.5, 0.5], n=2
    meetings._gallery_remove("나", [0.0, 1.0])
    with open(str(tmp_path / "g.json"), encoding="utf-8") as f:
        g = json.load(f)
    assert g["나"]["n"] == 1
    assert abs(g["나"]["emb"][0] - 1.0) < 1e-9 and abs(g["나"]["emb"][1]) < 1e-9


def test_named_cluster_has_correction_form(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": "박영희 본부장", "score": 0.9,
         "suspect_merge": False, "emb": [1.0], "quotes": [], "turns": []}])
    code, body = meetings.render_detail_page(mid, "tok")
    assert code == 200
    assert "정정" in body and f"/meetings/{mid}/speakers/name" in body


# --- 용어 교정 (STT 오인식 → 용어집 축적) ---

def test_add_term_appends_and_dedupes(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "GLOSSARY", str(tmp_path / "glossary.tsv"))
    mid = meetings.create_meeting("본문", "t", "paste")
    code, _, loc = meetings.handle_add_term(mid, {"wrong": ["민더브"], "right": ["WinDbg"]})
    assert code == 302 and loc == f"/meetings/{mid}#terms"
    code, _, _ = meetings.handle_add_term(mid, {"wrong": ["민더브"], "right": ["WinDbg"]})
    assert code == 302                        # 중복 등록해도 한 줄만
    assert meetings.load_glossary() == [("민더브", "WinDbg")]


def test_add_term_rejects_empty(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "GLOSSARY", str(tmp_path / "glossary.tsv"))
    mid = meetings.create_meeting("본문", "t", "paste")
    code, _, _ = meetings.handle_add_term(mid, {"wrong": [" "], "right": ["X"]})
    assert code == 400
    assert meetings.load_glossary() == []


def test_terms_card_lists_uncertain_marks(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "GLOSSARY", str(tmp_path / "glossary.tsv"))
    mid = meetings.create_meeting("본문", "t", "paste")
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("회의 주체는 송미경 본부장(?) 그리고 네오캔버스(?) 기반, 네오캔버스(?) 재론")
    code, body = meetings.render_detail_page(mid, "tok")
    assert code == 200
    assert "송미경 본부장" in body and "네오캔버스" in body
    assert body.count("네오캔버스") >= 1      # 중복은 1회만 노출
    assert f"/meetings/{mid}/terms/add" in body


def test_prompt_references_glossary():
    # 용어집 자리는 상태 뿌리에서 채운다(이슈 #20204) — 틀에는 자리표시, 채운 글에는 그 벌의 경로.
    assert "{glossary}" in meetings.PROMPT
    assert meetings.GLOSSARY.endswith("stt-glossary.tsv")


def test_prompt_tells_the_session_to_keep_no():
    assert "\"no\"" in meetings.PROMPT


# --- I3: 같은 녹음이 두 회의가 되지 않는다 ---

def test_upload_rejects_duplicate_source(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "launch", lambda mid: ("s", 0, ""))
    code, _, loc1 = meetings.handle_upload({
        "text": ["본문"], "title": ["260810_165844_회의"], "source": ["audio"],
        "orig_name": ["음성 260810_165844_회의.m4a"]})
    assert code == 302
    # ✅ 마킹·_original 접미 차이로 이름이 갈려도 같은 녹음이다
    code, _, loc2 = meetings.handle_upload({
        "text": ["본문"], "title": ["260810_165844_회의"], "source": ["file"],
        "orig_name": ["음성 260810_165844_회의 ✅_original2.txt"]})
    # 기존 회의로 되돌리고, dup=1 로 '합쳐졌음'을 호출자에게 알린다
    assert code == 302 and loc2 == loc1 + "?dup=1"
    assert len(meetings.list_meetings()) == 1


def test_upload_stores_source_key(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "launch", lambda mid: ("s", 0, ""))
    _, _, loc = meetings.handle_upload({
        "text": ["본문"], "title": ["회의"], "source": ["audio"],
        "orig_name": ["음성 회의.m4a"]})
    mid = loc.split("/")[-1]
    assert meetings.load_meta(mid).get("source_key") == "회의"


def test_name_speaker_collapses_whitespace(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": None, "score": 0.4,
         "suspect_merge": False, "emb": [1.0], "quotes": [], "turns": []}])
    meetings.handle_name_speaker(mid, {"name": ["박영희\n본부장"], "cid": ["0"]})
    assert meetings.load_speakers(mid)["clusters"][0]["name"] == "박영희 본부장"


def test_add_term_collapses_newlines(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "GLOSSARY", str(tmp_path / "g.tsv"))
    mid = meetings.create_meeting("본문", "t", "paste")
    meetings.handle_add_term(mid, {"wrong": ["윈더브\n엉뚱한줄"], "right": ["WinDbg"]})
    assert meetings.load_glossary() == [("윈더브 엉뚱한줄", "WinDbg")]


# --- I10: 이스케이프 회귀 그물 ---

def test_attributed_raw_escapes_body_and_name(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("00:00\n<script>alert(1)</script> 발언", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 1.0, "name": "<img src=x onerror=alert(1)>",
         "score": 0.9, "suspect_merge": False, "emb": [1.0], "quotes": [],
         "turns": [[0.0, 20.0]]}])
    html = meetings._attributed_raw_html(mid)
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert "<img src=x" not in html and "&lt;img src=x" in html


def test_speaker_card_escapes_name(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 1.0, "name": "<b>주입</b>", "score": 0.9,
         "suspect_merge": False, "emb": [1.0], "quotes": [], "turns": []}])
    _, body = meetings.render_detail_page(mid, "tok")
    assert "<b>주입</b>" not in body and "&lt;b&gt;주입&lt;/b&gt;" in body


def test_terms_card_escapes_marks(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "GLOSSARY", str(tmp_path / "g.tsv"))
    mid = meetings.create_meeting("본문", "t", "paste")
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("이름 A(?)")
    _, body = meetings.render_detail_page(mid, "tok")
    assert "이름 A" in body        # (?) 힌트 렌더 — 이스케이프 경로 확인용 앵커


def test_read_clip_rejects_bad_mid_even_if_file_exists(monkeypatch, tmp_path):
    """mid 가드가 진짜 그물인지 — 실제로 존재하는 파일을 나쁜 mid 로 노린다."""
    _use_tmp(monkeypatch, tmp_path)
    outside = tmp_path / "outside"
    os.makedirs(outside)
    with open(os.path.join(str(outside), "spkclip0_0.wav"), "wb") as f:
        f.write(b"SECRET")
    assert meetings.read_clip("../outside", "spkclip0_0.wav") is None
    assert meetings.read_clip("outside", "spkclip0_0.wav") is None


# --- 2R C2: 붙여넣기 dedup 이 본문을 삼키지 않는다 ---

def test_paste_same_title_creates_separate_meetings(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "launch", lambda mid: ("s", 0, ""))
    _, _, l1 = meetings.handle_upload({"text": ["1주차 내용"], "title": ["주간 스크럼"],
                                       "source": ["paste"]})
    _, _, l2 = meetings.handle_upload({"text": ["2주차 내용"], "title": ["주간 스크럼"],
                                       "source": ["paste"]})
    assert l1 != l2                                   # 본문이 삼켜지지 않는다
    assert len(meetings.list_meetings()) == 2
    assert meetings.read_text(l2.split("/")[-1], "raw.txt") == "2주차 내용"


def test_source_key_empty_without_orig_name():
    assert meetings.source_key("", "주간 스크럼") == ""
    assert meetings.source_key("음성 X.m4a", "무시됨") == "X"


# --- 2R C3: 감산은 '실제로 더한 벡터'로 ---

def test_correction_subtracts_gallery_emb_not_current(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))
    meetings._gallery_add("홍길동", [1.0, 0.0])       # 다른 회의 기여
    meetings._gallery_add("홍길동", [0.0, 1.0])       # 이 회의에서 더한 벡터
    mid = meetings.create_meeting("본문", "t", "paste")
    # 재식별로 emb 는 표류했지만 gallery_emb 가 원래 더한 벡터를 기억한다
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": "홍길동", "registered": True,
         "score": 0.9, "suspect_merge": False, "emb": [0.1, 0.99],
         "gallery_emb": [0.0, 1.0], "quotes": [], "turns": []}])
    meetings.handle_name_speaker(mid, {"name": ["홍길순"], "cid": ["0"]})
    with open(str(tmp_path / "g.json"), encoding="utf-8") as f:
        g = json.load(f)
    # 정확히 첫 기여만 남아야 한다
    assert g["홍길동"]["n"] == 1
    assert abs(g["홍길동"]["emb"][0] - 1.0) < 1e-9
    assert abs(g["홍길동"]["emb"][1]) < 1e-9


def test_naming_records_gallery_emb(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": None, "registered": False, "score": 0.3,
         "suspect_merge": False, "emb": [1.0, 0.0], "quotes": [], "turns": []}])
    meetings.handle_name_speaker(mid, {"name": ["홍길동"], "cid": ["0"]})
    assert meetings.load_speakers(mid)["clusters"][0]["gallery_emb"] == [1.0, 0.0]


# --- 2R I2: suspect_merge 는 참석자로 계상되지 않는다 ---

def test_attendees_excludes_suspect_merge(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": "유령", "registered": True, "score": 0.9,
         "suspect_merge": True, "emb": [1.0], "quotes": [], "turns": []},
        {"cid": 1, "minutes": 3.0, "name": "박영희 본부장", "registered": False,
         "score": 0.95, "suspect_merge": False, "emb": [0.0], "quotes": [],
         "turns": []}])
    assert meetings._who(mid) == "박영희 본부장"      # 유령은 이름도 「외 N」의 수도 아니다


# --- 2R I6: 익명 번호 충돌 없음 ---

def test_display_names_no_duplicate_anon_labels(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 1.0, "name": None, "suspect_merge": False,
         "emb": [1.0], "quotes": [], "turns": []},          # anon_no 없음
        {"cid": 1, "minutes": 1.0, "name": None, "anon_no": 1,
         "suspect_merge": False, "emb": [0.0], "quotes": [], "turns": []}])
    disp = meetings._display_names(meetings.load_speakers(mid))
    assert len(set(disp.values())) == 2       # 서로 다른 라벨


def test_anonymise_assigns_anon_no(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))
    mid = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, mid, [
        {"cid": 0, "minutes": 5.0, "name": None, "anon_no": 1, "registered": False,
         "score": 0.3, "suspect_merge": False, "emb": [1.0], "quotes": [], "turns": []},
        {"cid": 1, "minutes": 5.0, "name": "홍길동", "registered": True, "score": 0.4,
         "suspect_merge": False, "emb": [0.0], "quotes": [], "turns": []}])
    meetings.handle_name_speaker(mid, {"name": [""], "cid": ["1"]})   # 익명 전환
    c = meetings.load_speakers(mid)["clusters"][1]
    assert c["name"] is None and c["anon_no"] == 2      # 1번과 충돌하지 않는다


# 앞뒤 섹션에도 체크박스를 둔다 — 안 그러면 '다음 ## 에서 끊기' 로직을 지워도
# 테스트가 초록이다(정규식에 애초에 안 걸리는 글머리표만 있어서). 2026-08-11
# 변이 주입에서 실제로 통과해 fixture 를 고쳤다.
NOTES = """# 본부장님 회의

## 7. 결정 사항

- [ ] 이건 결정이지 액션이 아니다
- 서버 투 서버로 간다

## 8. 액션 아이템

- [ ] (정민호 PO) 알파은행의 통합 요청 배경 확인 — 재개발까지 고려한 요청인지
- [ ] (한지훈 프로) 서버 투 서버 전환 검토 — **로그 다운로드** 우선
- [x] (오준영 프로) 이미 끝난 것
- [ ] 담당 없는 항목

## 9. 미결·확인 필요

- [ ] 이건 미결이지 액션이 아니다
- 뭐가 남았나
"""


def test_parse_action_items():
    items = meetings.parse_action_items(NOTES)
    assert len(items) == 4
    assert items[0]["idx"] == 0
    assert items[0]["owner"] == "정민호 PO"
    assert items[0]["text"].startswith("알파은행의 통합 요청 배경 확인")
    assert items[2]["done"] is True
    assert items[3]["owner"] == ""
    assert items[3]["text"] == "담당 없는 항목"


def test_parse_takes_only_the_action_section():
    """앞뒤 섹션의 체크박스가 섞이면 결정·미결이 내 할 일로 둔갑한다.
    '다음 ## 에서 끊기'를 지우면 이 테스트가 빨개져야 한다(변이로 확인)."""
    items = meetings.parse_action_items(NOTES)
    texts = [i["text"] for i in items]
    assert len(items) == 4
    assert not any("결정이지 액션이 아니다" in t for t in texts)
    assert not any("미결이지 액션이 아니다" in t for t in texts)
    assert not any("뭐가 남았나" in t for t in texts)
    # idx 는 액션 섹션 안에서만 0부터 매겨져야 한다 — 앞 섹션을 세면 어긋난다
    assert [i["idx"] for i in items] == [0, 1, 2, 3]


def test_parse_unnumbered_heading():
    items = meetings.parse_action_items("## 액션 아이템\n\n- [ ] 하나\n")
    assert len(items) == 1


def test_parse_missing_section_returns_empty():
    assert meetings.parse_action_items("# 제목\n\n본문뿐\n") == []
    assert meetings.parse_action_items("") == []
    assert meetings.parse_action_items(None) == []


def test_parse_action_src_marker():
    """' [⏱ MM:SS]' 마커 → src 초. 마커는 text 에서 벗겨진다 — 그 텍스트가
    이슈 제목이 되므로 남기면 제목마다 시각이 달라붙는다(변이로 확인)."""
    items = meetings.parse_action_items(
        "## 액션 아이템\n\n"
        "- [ ] (김 프로) CORS 범위 확인 [⏱ 12:34]\n"
        "- [ ] 시 단위 마커 [⏱ 1:02:34]\n"
        "- [ ] 마커 없는 구 회의록 항목\n")
    assert items[0]["src"] == 12 * 60 + 34
    assert items[0]["text"] == "CORS 범위 확인"
    assert items[1]["src"] == 3600 + 2 * 60 + 34
    assert items[2]["src"] is None
    assert items[2]["text"] == "마커 없는 구 회의록 항목"


def test_plain_raw_html_anchors_ts_lines():
    html = meetings._plain_raw_html("머리말\n00:00\n첫 발화\n\n10:00\n둘째 발화\n")
    assert '<span id="t0">00:00</span>' in html
    assert '<span id="t600">10:00</span>' in html
    assert "머리말" in html and "둘째 발화" in html


def _make_done(monkeypatch, tmp_path, text="본문", title="t"):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting(text, title, "paste")
    meta = meetings.load_meta(mid)
    meta["status"] = "완료"
    meetings._write_meta(mid, meta)
    return mid


def test_handle_reviewed_set_and_clear(monkeypatch, tmp_path):
    mid = _make_done(monkeypatch, tmp_path)
    code, _, loc = meetings.handle_reviewed(mid, {})
    assert (code, loc) == (302, f"/meetings/{mid}")
    assert meetings.load_meta(mid)["reviewed"]["at"]
    meetings.handle_reviewed(mid, {"mode": ["clear"]})
    assert "reviewed" not in meetings.load_meta(mid)
    assert meetings.handle_reviewed("no-such", {})[0] == 404


def test_list_reviewed_states(monkeypatch, tmp_path):
    """목록 상태 낱말: 정리 중 / 완료+미확인=확인 필요 / 손 마킹=확인함."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    _use_tmp(monkeypatch, tmp_path / "m")
    (tmp_path / "m").mkdir(exist_ok=True)
    pending = meetings.create_meeting("본문", "aaa", "paste")
    done = meetings.create_meeting("본문", "bbb", "paste")
    meta = meetings.load_meta(done)
    meta["status"] = "완료"
    meetings._write_meta(done, meta)
    html = meetings.render_list_page("TOK")
    assert '<span class="mt-run">정리 중</span>' in html
    assert '<span class="mt-need">확인 필요</span>' in html
    meetings.handle_reviewed(done, {})
    html = meetings.render_list_page("TOK")
    assert '<span class="mt-done">확인함</span>' in html and '<span class="mt-need">' not in html
    assert pending  # 정리 중 건은 마킹과 무관하게 그대로다
    assert '<span class="mt-run">정리 중</span>' in html


def test_issue_extraction_derives_reviewed(monkeypatch, tmp_path):
    """이슈로 담았으면 손 마킹 없이도 확인함 — 상세·목록 둘 다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    mid = _make_done(monkeypatch, tmp_path, text="00:00\n본문")
    (tmp_path / mid / "notes.md").write_text(NOTES, encoding="utf-8")
    meetings.handle_to_issues(mid, {"pick": ["0"]})
    assert meetings._reviewed_how(mid, meetings.load_meta(mid),
                                  meetings._extracted_mids()) == "issues"
    html = meetings.render_list_page("TOK")
    assert '<span class="mt-need">' not in html
    # 이슈 파생은 「이슈로 확인」이다(#760 G6-26) — 푸는 길이 있는 손 확인(「확인함」)과 가른다.
    assert re.search(r'<span class="mt-done"[^>]*>이슈로 확인</span>', html)


def test_handle_reviewed_next_list_redirects_to_list(monkeypatch, tmp_path):
    """목록의 확인 단추(next=list)는 목록으로 복귀 — 상세로 튕기면 왕복 2탭 손해.
    next 는 키워드 매핑만이라 임의 값은 상세로 간다(open redirect 차단)."""
    mid = _make_done(monkeypatch, tmp_path)
    assert meetings.handle_reviewed(mid, {"next": ["list"]})[2] == "/meetings"
    meetings.handle_reviewed(mid, {"mode": ["clear"]})
    assert meetings.handle_reviewed(
        mid, {"next": ["https://evil"]})[2] == f"/meetings/{mid}"


def test_list_review_button_toggles(monkeypatch, tmp_path):
    """확인 필요·손 마킹 행에는 확인·해제 폼(set↔clear)이 있고 본문은 상세 링크.
    손 마킹을 누르면 다시 확인 필요로 되돌아온다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    mid = _make_done(monkeypatch, tmp_path)
    html = meetings.render_list_page("TOK")
    assert f'action="/meetings/{mid}/reviewed"' in html
    assert 'name="next" value="list"' in html
    assert 'name="mode" value="set"' in html
    assert f'<a class="rp-txt" data-nav-main href="/meetings/{mid}">' in html
    meetings.handle_reviewed(mid, {"next": ["list"]})
    html = meetings.render_list_page("TOK")
    assert 'name="mode" value="clear"' in html and '<span class="mt-done">확인함</span>' in html
    meetings.handle_reviewed(mid, {"mode": ["clear"], "next": ["list"]})
    assert 'name="mode" value="set"' in meetings.render_list_page("TOK")


def test_list_issue_derived_reviewed_is_not_a_button(monkeypatch, tmp_path):
    """이슈 파생 확인은 담긴 이슈가 증거 — 목록에서 해제 버튼이 아니다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    mid = _make_done(monkeypatch, tmp_path, text="00:00\n본문")
    (tmp_path / mid / "notes.md").write_text(NOTES, encoding="utf-8")
    meetings.handle_to_issues(mid, {"pick": ["0"]})
    html = meetings.render_list_page("TOK")
    assert re.search(r'<span class="mt-done"[^>]*>이슈로 확인</span>', html)   # #760 G6-26
    assert f'action="/meetings/{mid}/reviewed"' not in html
    assert f'<a class="rp-txt" data-nav-main href="/meetings/{mid}">' in html


def test_extracted_mids_none_on_db_failure(monkeypatch, tmp_path):
    """트래커 장애는 '모름'이지 '미확인'이 아니다 — 목록은 그대로 뜬다."""
    def boom():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    assert meetings._extracted_mids() is None
    _use_tmp(monkeypatch, tmp_path)
    meetings.create_meeting("본문", "t", "paste")
    assert '<span class="mt-run">정리 중</span>' in meetings.render_list_page("TOK")


def test_to_issues_creates_only_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)
    code, _b, loc = meetings.handle_to_issues("M1", {"pick": ["0", "3"]})
    assert (code, loc) == (200, "/meetings/M1")
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 2
    titles = {r["title"] for r in rows}
    assert "담당 없는 항목" in titles                       # idx 3
    assert any(t.startswith("알파은행의 통합 요청") for t in titles)   # idx 0
    assert not any("서버 투 서버 전환" in t for t in titles)      # idx 1 은 안 골랐다
    assert all(r["source"].startswith("meeting:M1#") for r in rows)
    assert all(r["source_url"] == "/meetings/M1" for r in rows)
    assert all("회의" in r["tags"] for r in rows)


def test_to_issues_is_idempotent(tmp_path, monkeypatch):
    """같은 회의록을 두 번 담아도 늘지 않는다(source 유니크)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)
    meetings.handle_to_issues("M1", {"pick": ["0"]})
    meetings.handle_to_issues("M1", {"pick": ["0"]})
    conn = tracker.connect()
    assert len(tracker.list_issues(conn)) == 1
    conn.close()


def test_to_issues_ignores_unknown_pick(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)
    meetings.handle_to_issues("M1", {"pick": ["99", "abc"]})
    conn = tracker.connect()
    assert tracker.list_issues(conn) == []
    conn.close()


def test_owner_goes_to_body_not_title(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)
    meetings.handle_to_issues("M1", {"pick": ["0"]})
    conn = tracker.connect()
    row = tracker.list_issues(conn)[0]
    conn.close()
    assert "정민호" not in row["title"]
    assert "정민호 PO" in row["body"]


def test_to_issues_one_merges_selection(tmp_path, monkeypatch):
    """여러 항목을 골라 '한 건으로 담기' — 이슈 1건, 본문에 항목 전부."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)
    code, _b, loc = meetings.handle_to_issues(
        "M1", {"pick": ["3", "0"], "mode": ["one"]})
    assert (code, loc) == (200, "/meetings/M1")
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 1
    r = rows[0]
    # 정렬 — 같은 선택은 순서 무관 같은 source 문자열이어야 DB 유니크가 잡는다
    assert r["source"] == "meeting:M1#0,3"
    assert "액션 2건" in r["title"]
    assert "알파은행의 통합 요청" in r["body"]
    assert "담당 없는 항목" in r["body"]
    assert "정민호 PO" in r["body"]
    assert r["source_url"] == "/meetings/M1"
    assert "회의" in r["tags"]


def test_to_issues_one_skips_taken_and_single_falls_to_each(tmp_path, monkeypatch):
    """묶음 선택에 이미 담긴 항목이 섞이면 거르고, 남은 1건은 각각 담기와 같다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)
    meetings.handle_to_issues("M1", {"pick": ["0"]})
    meetings.handle_to_issues("M1", {"pick": ["0", "3"], "mode": ["one"]})
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 2
    assert {r["source"] for r in rows} == {"meeting:M1#0", "meeting:M1#3"}
    assert any(r["title"] == "담당 없는 항목" for r in rows)   # '액션 1건' 제목 아님


def test_to_issues_each_skips_idx_inside_merged(tmp_path, monkeypatch):
    """묶음('#0,3')에 든 항목을 다시 각각 담아도 안 는다 — source 문자열이 달라
    DB 유니크가 못 막는 자리라 앱이 걸러야 한다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)
    meetings.handle_to_issues("M1", {"pick": ["0", "3"], "mode": ["one"]})
    meetings.handle_to_issues("M1", {"pick": ["0"]})
    conn = tracker.connect()
    assert len(tracker.list_issues(conn)) == 1
    conn.close()


def test_to_issues_one_is_idempotent(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)
    meetings.handle_to_issues("M1", {"pick": ["0", "3"], "mode": ["one"]})
    meetings.handle_to_issues("M1", {"pick": ["0", "3"], "mode": ["one"]})
    conn = tracker.connect()
    assert len(tracker.list_issues(conn)) == 1
    conn.close()


def test_issue_body_carries_meeting_context(tmp_path, monkeypatch):
    """회의록은 🗑 로 지워질 수 있다 — 출처 링크가 끊겨도 이슈만 보고 어느 회의
    몫인지 알도록 본문에 회의명·일시를 박제한다(각각·묶음 공통)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "주간 스크럼", "test")
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w") as f:
        f.write(NOTES)
    meetings.handle_to_issues(mid, {"pick": ["0"]})
    meetings.handle_to_issues(mid, {"pick": ["1", "3"], "mode": ["one"]})
    conn = tracker.connect()
    rows = tracker.list_issues(conn)
    conn.close()
    assert len(rows) == 2
    assert all("회의록: 주간 스크럼 · " in r["body"] for r in rows)
    merged = next(r for r in rows if "," in r["source"])
    # 제목은 회의 구분 마킹(subject → notes 첫 제목 폴백)에서 온다
    assert merged["title"] == "본부장님 회의 — 액션 2건"


def test_to_issues_post_shows_db_failure(tmp_path, monkeypatch):
    """담기 POST 의 DB 실패가 500 으로 접히면 폰에서 고른 선택이 소리 없이
    사라진다 — issues.handle_* 과 같은 이유로 화면으로 낸다."""
    monkeypatch.setattr(meetings, "read_text", lambda mid, name: NOTES)

    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    code, html, loc = meetings.handle_to_issues("M1", {"pick": ["0"]})
    assert (code, loc) == (200, None)
    assert "담지 못했다" in html
    assert "database is locked" in html


def test_old_form_merges_into_one_issue_and_skips_taken_ones(tmp_path, monkeypatch):
    """열어 둔 옛 화면의 「한 건으로」는 고른 것을 이슈 하나로 담고, 이미 담긴 것은 다시 담지 않는다."""
    mid = _make_done(monkeypatch, tmp_path)
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w") as f:
        f.write(NOTES)

    def issues():
        conn = tracker.connect()
        try:
            return [it["issue"] for it in picks.board(mid, conn)["items"]]
        finally:
            conn.close()

    meetings.handle_to_issues(mid, {"pick": ["0", "3"], "mode": ["one"]})
    first = issues()
    assert first[0] and first[0] == first[3] and not first[1]
    meetings.handle_to_issues(mid, {"pick": ["0", "1", "3"], "mode": ["one"]})
    then = issues()
    assert (then[0], then[3]) == (first[0], first[3])
    assert then[1] and then[1] != first[0]          # 남은 하나는 따로 선다


def test_strip_emphasis_keeps_content():
    """액션 본문은 이슈 **제목**이 되는데 제목은 markdown 을 렌더하지 않는다 —
    별표를 안 벗기면 화면에 '**CORS 정책**' 그대로 나온다(2026-08-11 실측)."""
    assert meetings.strip_emphasis("**로그 다운로드** 우선") == "로그 다운로드 우선"
    assert meetings.strip_emphasis("`code` 와 *em*") == "code 와 em"
    assert meetings.strip_emphasis("별표 없음") == "별표 없음"
    assert meetings.strip_emphasis("") == ""
    assert meetings.strip_emphasis(None) == ""


def test_action_item_text_has_no_markdown_markup():
    items = meetings.parse_action_items(NOTES)
    assert all("**" not in i["text"] for i in items)
    assert any("로그 다운로드 우선" in i["text"] for i in items)


def test_picks_come_before_speakers(tmp_path, monkeypatch):
    """회의록을 열고 실제로 하는 일은 되짚어 읽고 내 몫을 고르는 것 — 화자·용어 뒤로 밀면
    스크롤 끝에 있어 안 쓰게 된다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "회의", "test")
    meetings._write_meta(mid, dict(meetings.load_meta(mid), status="완료"))
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w") as f:
        f.write(NOTES)
    _make_speakers(tmp_path, mid, [{"cid": 0, "minutes": 5.0, "name": "본부장", "score": 0.9, "emb": [1.0], "quotes": [], "turns": []}])
    _code, html = meetings.render_detail_page(mid, "TOK")
    at = [html.index(s) for s in ('id="pick"', "data-mt-sum", 'id="spk"', 'id="terms"')]
    assert at == sorted(at), at


def test_detail_page_survives_tracker_failure(tmp_path, monkeypatch):
    """DB 장애가 회의록 전체를 500 으로 만들면 안 된다 — 화자·용어·정리본은 트래커와 무관하다.
    디스크가 차거나 권한이 틀어지면 실제로 발화하는 경로다."""
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("본문", "회의", "test")
    meetings._write_meta(mid, dict(meetings.load_meta(mid), status="완료"))
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w") as f:
        f.write(NOTES)

    def boom(*a, **kw):
        raise OSError("disk I/O error")
    monkeypatch.setattr(tracker, "connect", boom)

    code, html = meetings.render_detail_page(mid, "TOK")
    assert code == 200
    assert "결정 사항" in html                       # 정리본은 그대로 보인다
    assert "무엇을 골랐는지 읽지 못했다" in html      # 실패는 실패로 보인다


# ── 페이지 스크립트가 전역 이름을 흘리지 않는다(이슈 #735 발견 9) ──────────────
# `_UPLOAD_JS` 는 var 여덟과 함수 둘을 전역에 흘렸다(stt, txt, enc, oenc, oname, src, ttl, buf,
# sniff, show). 셸 스크립트가 전부 즉시 실행 함수 하나로 도는 것과 같은 꼴로 가뒀다.
# 한 건의 앵커 착지는 `web/meetings.js` 로 갔다 — 그 파일은 `test_meetings_2310.py` 가 실제로 돌려 잰다.

def _script_body(block):
    s = block.strip()
    assert s.startswith("<script>") and s.endswith("</script>")
    return s[len("<script>"):-len("</script>")].strip()


def _first_close(js):
    """맨 앞 여는 괄호가 처음 닫히는 자리. 문자열과 정규식 안의 괄호도 짝이
    맞는다고 본다(두 스크립트는 그렇다). 짝이 안 맞게 고치면 이 그물이 빨개지는
    쪽으로 틀리므로, 그때 이 가정을 다시 본다."""
    depth = 0
    for i, ch in enumerate(js):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
            if depth == 0:
                return i
    return -1


@pytest.mark.parametrize("name", ["_UPLOAD_JS"])
def test_page_script_is_one_iife(name):
    """스크립트 전체가 즉시 실행 함수 하나다. 앞뒤 글자만 보면 `})(); var x;`
    처럼 감싼 뒤에 이어 붙인 선언을 놓친다. 그래서 맨 앞 괄호가 **맨 끝 `})();`
    의 `)` 에서** 처음 닫히는지까지 잰다."""
    js = _script_body(getattr(meetings, name))
    assert js.startswith("(function(){") and js.endswith("})();"), name
    assert _first_close(js) == len(js) - len("();") - 1, name


@pytest.mark.parametrize("name", ["_UPLOAD_JS"])
def test_page_script_parses(name, tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — 문법 검사를 건너뛴다")
    f = tmp_path / "page.js"
    f.write_text(_script_body(getattr(meetings, name)), encoding="utf-8")
    p = subprocess.run([node, "--check", str(f)], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr


# ── 이슈 #801 — 정리 세션이 완료 표시 없이 끝나면 「실패」로 보인다 ──────────────
# 2026-09-29 실측: 권한 판정 서버 오류로 세션의 쓰기가 전부 막혀 meta.json 도 못 고친 채
# 끝났고, 관제소는 「처리중」만 보여 실패와 진행 중을 가를 수 없었다. 판정 근거는 세션이
# 쓰는 meta 가 아니라 관제소가 발사 때 남긴 label 과 그 프로세스의 생사다.

def _pending_with_run(monkeypatch, tmp_path, label="subexec-1-x", age=3600, rc=0):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("00:00\n녹취", "t", "paste")
    meta = meetings.load_meta(mid)
    meta["run"] = {"label": label, "at": int(meetings.time.time()) - age, "rc": rc}
    meetings._write_meta(mid, meta)
    return mid


def test_launch_records_run_label_and_keeps_status(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취", "t", "paste")
    monkeypatch.setattr(meetings.dispatch, "run_claude",
                        lambda *a, **kw: ("subexec-9-abc", 0, "once · subexec-9-abc"))
    meetings.launch(mid)
    meta = meetings.load_meta(mid)
    assert meta["run"]["label"] == "subexec-9-abc" and meta["run"]["rc"] == 0
    assert meta["run"]["at"] > 0
    assert meta["status"] == "처리중"


def test_run_failed_matrix(monkeypatch, tmp_path):
    mid = _pending_with_run(monkeypatch, tmp_path)
    meta = meetings.load_meta(mid)
    assert meetings.run_failed(meta, set()) is True                 # 끝났는데 처리중
    assert meetings.run_failed(meta, {"subexec-1-x"}) is False      # 아직 도는 중
    assert meetings.run_failed(meta, None) is False                 # 원격 발사 — 모른다
    assert meetings.run_failed({**meta, "status": "완료"}, set()) is False
    old = {k: v for k, v in meta.items() if k != "run"}
    assert meetings.run_failed(old, set()) is False                 # run 없는 옛 회의 — 종전대로
    fresh = {**meta, "run": {**meta["run"], "at": int(meetings.time.time())}}
    assert meetings.run_failed(fresh, set()) is False               # 발사 직후 유예
    bad = {**meta, "run": {**meta["run"], "rc": 2}}
    assert meetings.run_failed(bad, None) is True                   # 발사 자체가 실패
    nameless = {**meta, "run": {"label": "", "at": 1, "rc": 1}}
    assert meetings.run_failed(nameless, set()) is True             # 이름이 붙기 전에 졌다
    assert meetings.run_failed({**meta, "run": {"label": "", "at": 1, "rc": None}}, set()) is False     # 떴는지 모른다


def test_live_run_labels_sees_a_named_process(monkeypatch):
    monkeypatch.setattr(meetings, "CLAUDE_RUN_LOCAL", False)
    monkeypatch.setattr(meetings, "CLAUDE_RUN_SSH", "localhost")
    p = subprocess.Popen(["python3", "-c", "import time; time.sleep(30)",
                          "--name", "subexec-801-probe"])
    try:
        assert "subexec-801-probe" in meetings._live_run_labels()
    finally:
        p.kill()
        p.wait()
    monkeypatch.setattr(meetings, "CLAUDE_RUN_SSH", "other-host")
    assert meetings._live_run_labels() is None
    # 로컬 길(`run_ssh = "local"`, 팀 설치 기본)도 이 머신이다 — 「모른다」로 떨어지면 안 된다.
    monkeypatch.setattr(meetings, "CLAUDE_RUN_LOCAL", True)
    monkeypatch.setattr(meetings, "CLAUDE_RUN_SSH", "local")
    assert meetings._live_run_labels() is not None


def test_list_page_shows_failed_state(monkeypatch, tmp_path):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    _pending_with_run(monkeypatch, tmp_path / "m")
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    html = meetings.render_list_page("TOK")
    assert '<span class="mt-fail">정리 실패</span>' in html and '정리 중' not in html
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {"subexec-1-x"})
    assert '<span class="mt-run">정리 중</span>' in meetings.render_list_page("TOK")


def test_detail_page_shows_session_last_words_and_stops_refreshing(monkeypatch, tmp_path):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    mid = _pending_with_run(monkeypatch, tmp_path / "m")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "once-subexec-1-x.log").write_text(
        "Permission allow rule (.claude/settings.local.json): Bash(cp *) has a wildcard\n"
        "회의록 정리를 끝내지 못했습니다.\n권한 확인 서버가 회복되면 다시 실행해 주세요.\n",
        encoding="utf-8")
    monkeypatch.setattr(meetings, "ONCE_LOG_DIR", str(logs))
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    code, html = meetings.render_detail_page(mid, "TOK")
    assert code == 200
    assert 'warning</span> 정리 실패' in html
    assert "끝내지 못했습니다" in html and "회복되면" in html
    assert "Permission allow rule" not in html
    assert "30초 갱신" not in html
    assert "완료되면 폰 알림이 온다" not in html        # 실패와 모순되는 「정리 중」 안내는 안 싣는다
    # 로그가 지워졌어도(최근 20개만 남는다) 실패는 그대로 보인다
    (logs / "once-subexec-1-x.log").unlink()
    code, html = meetings.render_detail_page(mid, "TOK")
    assert 'warning</span> 정리 실패' in html and "30초 갱신" not in html


def _old_meta(mid, **extra):
    """번호가 없던 시절의 메타 한 건 — 소급 대상."""
    os.makedirs(os.path.join(meetings.MEETINGS_DIR, mid))
    meetings._write_meta(mid, {"title": "옛 회의", "created": "2026-01-01 00:00",
                               "source": "paste", "status": "완료", **extra})


def test_create_meeting_assigns_serial_numbers(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    a = meetings.create_meeting("본문 A", "첫 회의", "paste")
    b = meetings.create_meeting("본문 B", "둘째 회의", "paste")
    assert meetings.load_meta(a)["no"] == 1
    assert meetings.load_meta(b)["no"] == 2
    assert meetings.find_by_no(2) == b
    assert meetings.find_by_no(3) is None


def test_serial_number_is_not_reused_after_delete(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    meetings.create_meeting("본문 A", "첫 회의", "paste")
    b = meetings.create_meeting("본문 B", "둘째 회의", "paste")
    assert meetings.handle_delete(b)[0] == 302
    c = meetings.create_meeting("본문 C", "셋째 회의", "paste")
    assert meetings.load_meta(c)["no"] == 3
    assert meetings.find_by_no(2) is None


def test_find_by_no_on_missing_dir_is_none(monkeypatch, tmp_path):
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "none"))
    assert meetings.find_by_no(1) is None


def test_next_no_is_unique_across_threads(monkeypatch, tmp_path):
    import threading
    _use_tmp(monkeypatch, tmp_path)
    got = []
    ts = [threading.Thread(target=lambda: got.append(meetings._next_no()))
          for _ in range(40)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(got) == list(range(1, 41))


def test_broken_seq_file_falls_back_to_meta_max(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    _old_meta("20260101-000000", no=7)
    with open(os.path.join(meetings.MEETINGS_DIR, ".seq"), "w") as f:
        f.write("garbage")
    assert meetings._next_no() == 8


def test_seq_file_is_not_a_meeting(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    meetings.create_meeting("본문", "회의", "paste")
    assert os.path.exists(os.path.join(meetings.MEETINGS_DIR, ".seq"))
    assert len(meetings.list_meetings()) == 1


def test_list_and_detail_show_the_number(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    _old_meta("20260101-000000", no=7)
    _old_meta("20260102-000000")                 # 번호 없는 옛 메타 — 표기 생략
    listing = meetings.render_list_page("tok")
    assert listing.count("data-wd-name>M7 · ") == 1     # 번호 없는 행에는 표기가 없다(고르는 동안의 꼬리는 따로 있다)
    assert "None" not in listing
    code, detail = meetings.render_detail_page("20260101-000000", "tok")
    assert code == 200 and "M7 · " in detail
    code, plain = meetings.render_detail_page("20260102-000000", "tok")
    assert code == 200 and "M7" not in plain and "None" not in plain


def test_failed_numbering_still_saves_the_meeting(monkeypatch, tmp_path, capsys):
    _use_tmp(monkeypatch, tmp_path)

    def _boom():
        raise OSError(".seq 를 못 연다")
    monkeypatch.setattr(meetings, "_next_no", _boom)
    mid = meetings.create_meeting("본문", "회의", "paste")
    meta = meetings.load_meta(mid)
    assert meta is not None and "no" not in meta          # 본문은 남고 번호만 비었다
    assert ".seq 를 못 연다" in capsys.readouterr().err    # 조용히 삼키지 않는다


# ── 관제소 위치(이슈 #1052 판 C) — spk-identify 경로는 `config.CLI_ROOT` 에서, 스크립트는 제 자리에서 ──

_WD = os.path.dirname(os.path.dirname(_PLUGIN))


def test_prompt_runs_spk_identify_from_cli_root(tmp_path):
    """정리 세션의 0단계 명령은 site `[paths] cli_bin` 의 부모(`CLI_ROOT`) 아래 meetings 스크립트다."""
    site = tmp_path / "site.toml"
    site.write_text(f'[paths]\ncli_bin = "{tmp_path}/wd/bin"\n', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("WATCHDOG_", "OPS_SVC_", "PYTEST_"))}
    env.update(HOME=str(tmp_path), WATCHDOG_SITE=str(site))
    code = ("import json, sys; sys.path.insert(0, 'plugins/meetings'); import meetings\n"
            "print(json.dumps(meetings.prompt_text(d='/D', title='T', mid='M')))\n")
    p = subprocess.run([sys.executable, "-c", code], cwd=_WD, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-3000:]
    text = json.loads(p.stdout.strip().splitlines()[-1])
    assert f"0. Run: {tmp_path}/wd/plugins/meetings/bin/spk-identify M\n" in text
    assert text.count("spk-identify") == 1


@pytest.mark.parametrize("name", ["spk-identify", "stt-audio-ingest"])
def test_spk_scripts_cd_to_own_dir(tmp_path, name):
    """스크립트는 제 자리의 meetings 디렉터리로 들어간다 — 홈 아래 고정 자리가 아니다.
    전체는 돌리지 않고(venv·폰) `cd` 줄까지만 떼어 임시 자리로 복사한 사본에서 잰다."""
    src = os.path.join(_PLUGIN, "bin", name)
    assert subprocess.run(["bash", "-n", src]).returncode == 0
    lines = open(src, encoding="utf-8").read().splitlines()
    cd_line = next(ln for ln in lines if ln.startswith("cd "))
    meet = tmp_path / "x" / "plugins" / "meetings"
    (meet / "bin").mkdir(parents=True)
    copy = meet / "bin" / name
    copy.write_text("#!/usr/bin/env bash\nlog(){ :; }\n" + cd_line + "\npwd -P\n", encoding="utf-8")
    copy.chmod(0o755)
    link = tmp_path / "link"
    link.symlink_to(copy)          # 심링크로 불려도 제 실제 자리로 간다
    for argv0 in (str(copy), str(link)):
        p = subprocess.run([argv0], cwd=str(tmp_path), env={**os.environ, "HOME": str(tmp_path / "h")},
                           capture_output=True, text=True, timeout=30)
        assert p.returncode == 0, p.stderr
        assert p.stdout.strip() == str(meet.resolve())


def test_source_is_shown_in_words():
    """회의록과 메모 화면이 `app` 같은 저장 값을 그대로 보이지 않는다."""
    assert [meetings.source_word({"source": x}) for x in ("app", "audio", "file", "paste", "옛값", None)] == \
        ["폰 앱", "녹음", "파일", "붙여 넣기", "옛값", ""]


# ── 정리 세션의 모델·effort(이슈 #20644) ─────────────────────────────────

def _set(key, value):
    conn = tracker.connect()
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES(?,?,'')", (key, value))
    conn.commit()
    conn.close()


def _tidy_launcher(monkeypatch, tmp_path, res=("s", 0, "")):
    """부를 때마다 회의록 하나를 만들어 띄우고 `(id, 실린 인자)` 를 내는 함수."""
    from helpers import launch_from_registry
    _use_tmp(monkeypatch, tmp_path)
    (tmp_path / "repo").mkdir()
    conn = tracker.connect()
    launch_from_registry(monkeypatch, conn, tmp_path / "repo")
    conn.close()
    calls = []
    monkeypatch.setattr(meetings.dispatch, "run_claude", lambda *a, **kw: calls.append(kw) or res)

    def launch():
        mid = meetings.create_meeting("녹취", "주간", "file")
        meetings.launch(mid)
        return mid, calls[-1]
    return launch


def test_launch_takes_model_and_effort_from_settings(monkeypatch, tmp_path):
    """공장값은 지금 그대로고 설정 칸을 바꾸면 그 값이 실린다. 설정을 못 읽으면 공장값으로 띄운다."""
    launch = _tidy_launcher(monkeypatch, tmp_path)
    _mid, kw = launch()
    assert (kw["model"], kw["effort"], kw["picked"]) == ("opus", None, ())         # 공장값은 아무도 안 골랐다
    _set("meetings.tidy_model", "opus")                                # 값이 같아도 사람이 고른 것이다 — 설정 화면은
    _set(meetings.defaults.OWN_PREFIX + "meetings.tidy_model", "1")    # 내 값 표지를 함께 쓴다(`defaults.put`)
    _mid, kw = launch()
    assert (kw["model"], kw["picked"]) == ("opus", ("model",))
    _set("meetings.tidy_model", "sonnet")
    _set("meetings.tidy_effort", "high")
    _mid, kw = launch()
    assert (kw["model"], kw["effort"], kw["picked"]) == ("sonnet", "high", ("model", "effort"))

    def broken(conn, spec, user=None):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(meetings.defaults, "resolve_spec", broken)
    _mid, kw = launch()
    assert (kw["model"], kw["effort"], kw["picked"]) == ("opus", None, ())


def test_launch_records_swapped_value(monkeypatch, tmp_path):
    """고른 값을 바꿔 띄웠으면(`dispatch.Launched`) 그 한 줄이 meta.run 에 남는다."""
    res = meetings.dispatch.Launched(("s", 0, ""))
    res.used, res.note = {"model": "x"}, "x 모델로 띄웠다"
    mid, _kw = _tidy_launcher(monkeypatch, tmp_path, res)()
    assert meetings.load_meta(mid)["run"]["note"] == "x 모델로 띄웠다"
    _code, html = meetings.render_detail_page(mid, "tok")
    head = html[html.index('class="mt-tail"'):html.index("</header>")]
    assert "x 모델로 띄웠다" in head                     # 남기기만 하면 아무도 못 읽는다


def test_launch_settings_stand_in_the_meetings_card(monkeypatch):
    """발사 칸 여덟, 고를 할 일의 칸 둘(이슈 #20788), 녹음에서 「이슈로」의 칸 둘(이슈 #20856), 찍은 사진의 칸 넷은 「회의록」 카드에 선다. 발사 칸은 팀에 걸 때 묻지 않는다."""
    import importlib.util

    import defaults

    # 이름 `plugin` 은 플러그인마다 있어, 한 프로세스에서 먼저 실린 다른 플러그인의 것이 잡힌다 — 경로로 싣는다
    spec = importlib.util.spec_from_file_location("wdplugin_meetings_t", os.path.join(_PLUGIN, "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)

    class Reg:
        got = []

        def setting(self, spec, *, group=None):
            self.got.append((spec, group))

        def __getattr__(self, name):
            return lambda *a, **kw: None
    reg = Reg()
    plugin.register(reg)
    assert [(s.key, s.default, s.pick, s.team_ask, g) for s, g in reg.got] == [
        (f"meetings.{use}_{what}", default, f"session.{what}", False, ("meetings", "회의록"))
        for use in ("tidy", "memo", "reply")
        for what, default in (("model", "opus"), ("effort", "-"))] + [
        (key, default, "", None, ("meetings", "회의록")) for key, default in (
            ("meetings.me", ""), ("meetings.pick_ask", "mine"), ("meetings.join_gap", "30"), ("meetings.join_notify", "1"),
            ("thoughts.issue_text", "write"), ("thoughts.issue_open", "window"), ("thoughts.clean_after", "10"), ("thoughts.issue_many", "each"),
            ("photos.auto", "auto"), ("photos.near", "30"), ("photos.wait", "2d"), ("photos.read", "now"))] + [
        (f"photos.{what}", default, f"session.{what}", False, ("meetings", "회의록")) for what, default in (("model", "opus"), ("effort", "-"))]
    mine = {s.key for s, _g in reg.got}             # 플러그인이 이미 실렸으면 제 키와 겹친다 — 표에서 빼고 늘 잰다
    monkeypatch.setattr(defaults, "_BY_KEY", {k: v for k, v in defaults._BY_KEY.items() if k not in mine})
    defaults.check_specs(reg.got)


# ── 이슈 #20743 — 정리 세션의 허용 규칙과 정리 규칙 파일 ──────────────


def test_tidy_allow_opens_only_what_the_session_uses(monkeypatch, tmp_path):
    """그 건의 폴더, 교정표, 규칙 파일, 두 명령만 연다. `~` 로 적힌 명령은 편 꼴도, 링크를 지나는 자리는 두 경로를 다 적는다."""
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    monkeypatch.setattr(meetings, "GLOSSARY", "/w/terms.tsv")
    monkeypatch.setenv("HOME", "/h")
    monkeypatch.setattr(meetings, "CLI_BIN", "~/b")
    got = meetings.tidy_allow(str(link), '~/b/notify "끝: 제목" --url "u"', ("/s/spk-identify 1",), ("/r/rules.md",))
    assert got == [f"Read(/{link}/**)", f"Edit(/{link}/**)", f"Read(/{real}/**)", f"Edit(/{real}/**)",
                   "Read(//w/terms.tsv)", "Read(//r/rules.md)", "Bash(/s/spk-identify 1:*)", "Bash(~/b/notify:*)", "Bash(/h/b/notify:*)"]


@pytest.mark.parametrize("line", ['bash -c "notify x"', 'curl -s -H "Auth: x" -d "글"', '/usr/bin/curl "글"', '"/x/notify" "a"', "notify '글 <subject>'"])
def test_plugin_notify_lines_are_never_opened(capsys, line):
    """플러그인이 끼운 알림 줄을 열면 녹취 속 글이 바깥으로 나갈 길이 된다."""
    assert not [r for r in meetings.tidy_allow("/d", line) if r.startswith("Bash(")]
    assert "허용 규칙에 넣지 않는다" in capsys.readouterr().err


def test_raised_launch_shows_its_reason(monkeypatch, tmp_path):
    """예외로 진 발사는 부르는 쪽이 삼킨다 — 까닭은 메타에만 남는다."""
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취", "t", "paste")
    def boom(*a, **kw):
        raise FileNotFoundError(2, "No such file or directory", "ssh")
    monkeypatch.setattr(meetings.dispatch, "run_claude", boom)
    assert meetings.handle_rerun(mid)[0] == 302
    html = meetings.render_detail_page(mid, "tok")[1]
    assert "정리 세션을 띄우지 못했다" in html and "No such file or directory" in html


def test_launch_carries_allow_rules_for_every_path_in_the_prompt(monkeypatch, tmp_path):
    """발사문이 시키는 읽기·쓰기·명령이 모두 규칙에 있다 — 빠지면 새로 깐 관제소에서만 멈춘다."""
    import prompt_pieces
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취", "t", "paste")
    seen = {}
    monkeypatch.setattr(meetings.dispatch, "run_claude", lambda prompt, seq, **kw: seen.update(kw, prompt=prompt) or ("s", 0, ""))
    meetings.launch(mid)
    allow, d = seen["allow"], tmp_path / mid
    assert f"Read(/{d}/**)" in allow and f"Edit(/{d}/**)" in allow
    assert f"Read(/{meetings.GLOSSARY})" in allow
    assert f"Read(/{os.path.abspath(os.path.expanduser(meetings.rules_file()))})" in allow
    runs = re.findall(r"Run:\s+(\S+)", prompt_pieces.fill_machine(seen["prompt"]))
    assert len(runs) == 2
    for cmd in runs:
        assert any(r.startswith(f"Bash({cmd}") for r in allow), cmd
    assert not any(r.startswith(("Bash(:", "Bash(*", "Bash(python")) for r in allow)
    assert seen["shut"] == [str(d), str(tmp_path)] and f"Edit(/{tmp_path}/**)" not in allow      # 지난 회의록은 읽기만(이슈 #20882)
    for f in (meetings.GLOSSARY, meetings.rules_file()):        # 폴더 밖은 Read 도구로 안 열린다
        assert f"cat {f}" in seen["prompt"]


def test_rules_file_prefers_mine_only_when_it_has_the_sections(monkeypatch, tmp_path):
    """내 파일이 없거나 이름만 같은 남의 명령이면 관제소에 든 규칙을 쓴다. 그 파일에는 발사문이 가리키는 절이 있다."""
    monkeypatch.setenv("HOME", str(tmp_path))
    bundled = os.path.join(config.CLI_ROOT, "plugins", "meetings", "meeting-notes.md")
    assert meetings.rules_file() == bundled
    mine = tmp_path / ".claude" / "commands" / "meeting-notes.md"
    mine.parent.mkdir(parents=True)
    mine.write_text("# 내 회의 메모 명령\n정리 코어 라는 말만 있다\n", encoding="utf-8")
    assert meetings.rules_file() == bundled
    shipped = os.path.join(os.path.dirname(meetings.__file__), "meeting-notes.md")
    mine.write_text(open(shipped, encoding="utf-8").read(), encoding="utf-8")
    assert meetings.rules_file() == str(mine)
    text = open(shipped, encoding="utf-8").read()
    assert "### STT 오인식 보정" in text


def test_failed_launch_shows_its_reason(monkeypatch, tmp_path):
    """뜨지도 못한 발사는 세션 로그가 없다 — 발사가 남긴 사유를 보인다."""
    _use_tmp(monkeypatch, tmp_path)
    mid = meetings.create_meeting("녹취", "t", "paste")
    monkeypatch.setattr(meetings.dispatch, "run_claude", lambda *a, **kw: ("s", 2, "refused: <까닭>"))
    meetings.launch(mid)
    _code, html = meetings.render_detail_page(mid, "tok")
    assert "정리 세션을 띄우지 못했다" in html and "refused: &lt;까닭&gt;" in html and "최근 20개만" not in html


# ── 합친 회의록에서 이어받은 이름 고치기(이슈 #20811) ──────────────────────

@pytest.fixture
def gallery(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "g.json"))

    def read():
        with open(str(tmp_path / "g.json"), encoding="utf-8") as f:
            return json.load(f)
    return read


def _voice(cid, **more):
    return {"cid": cid, "minutes": 5.0, "name": None, "registered": False, "score": 0.4, "suspect_merge": False,
            "emb": [1.0, 0.0], "clips": [], "quotes": [], "turns": [], **more}


def _inherited(tmp_path):
    """나뉜 둘에서 「김하늘」을 등록하고, 그 이름을 이어받은 합친 회의록을 만든다."""
    parts = []
    for cid in (0, 3):
        mid = meetings.create_meeting("본문", "t", "paste")
        _make_speakers(tmp_path, mid, [_voice(cid)])
        meetings.handle_name_speaker(mid, {"name": ["김하늘"], "cid": [str(cid)]})
        parts.append(mid)
    joined = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, joined, [_voice(0, name="김하늘", clips=["spkclip0_0.wav"],
                                             **{"from": [[parts[0], 0], [parts[1], 3]]})])
    return joined, parts


def _first(mid):
    return meetings.load_speakers(mid)["clusters"][0]


def test_renaming_an_inherited_name_moves_the_part_share_once(gallery, tmp_path):
    joined, parts = _inherited(tmp_path)
    assert gallery()["김하늘"]["n"] == 2
    clip = tmp_path / joined / "spkclip0_0.wav"
    clip.write_bytes(b"x")
    code, _, loc = meetings.handle_name_speaker(joined, {"name": ["박서준"], "cid": ["0"]})
    assert code == 302 and loc == f"/meetings/{joined}#spk"
    assert "김하늘" not in gallery() and gallery()["박서준"]["n"] == 2
    assert [(_first(m)["name"], _first(m)["registered"]) for m in parts] == [("박서준", True)] * 2
    one = _first(joined)
    assert one["name"] == "박서준" and one["registered"] is False and len(one["from"]) == 2
    assert one["clips"] == [] and not clip.exists()
    assert "수동 등록" in meetings._speakers_card(joined, "tok")


def test_undoing_after_a_rename_never_subtracts_twice(gallery, tmp_path):
    joined, parts = _inherited(tmp_path)
    meetings.handle_name_speaker(joined, {"name": ["박서준"], "cid": ["0"]})
    meetings.handle_name_speaker(parts[0], {"name": [""], "cid": ["0"]})
    assert gallery()["박서준"]["n"] == 1
    # 나뉜 데서 따로 고친 이름은 합친 데서 다시 고쳐도 건드리지 않고, 뺀 몫을 또 빼지 않는다
    meetings.handle_name_speaker(joined, {"name": [""], "cid": ["0"]})
    assert gallery() == {} and _first(parts[0])["name"] is None and _first(parts[1])["name"] is None
    assert _first(joined)["name"] is None and _first(joined)["anon_no"] == 1


def test_a_name_first_given_on_the_joined_one_belongs_to_it(gallery, tmp_path):
    part = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, part, [_voice(0)])
    joined = meetings.create_meeting("본문", "t", "paste")
    _make_speakers(tmp_path, joined, [_voice(0)])
    meetings.handle_name_speaker(joined, {"name": ["김하늘"], "cid": ["0"]})
    assert _first(joined)["registered"] is True and _first(part)["name"] is None and gallery()["김하늘"]["n"] == 1


def test_an_inherited_name_whose_parts_moved_on_becomes_the_joined_ones_own(gallery, tmp_path):
    joined, parts = _inherited(tmp_path)
    for mid, cid in zip(parts, (0, 3)):
        meetings.handle_name_speaker(mid, {"name": ["이도윤"], "cid": [str(cid)]})
    meetings.handle_name_speaker(joined, {"name": ["박서준"], "cid": ["0"]})
    assert [_first(m)["name"] for m in parts] == ["이도윤"] * 2
    assert _first(joined)["registered"] is True and "from" not in _first(joined)
    assert gallery()["박서준"]["n"] == 1 and gallery()["이도윤"]["n"] == 2


def test_anonymizing_an_inherited_name_lets_go_of_the_parts(gallery, tmp_path):
    joined, parts = _inherited(tmp_path)
    meetings.handle_name_speaker(joined, {"name": [""], "cid": ["0"]})
    assert gallery() == {} and "from" not in _first(joined)
    meetings.handle_name_speaker(joined, {"name": ["박서준"], "cid": ["0"]})
    assert _first(joined)["registered"] is True and gallery()["박서준"]["n"] == 1
    assert [_first(m)["name"] for m in parts] == [None, None]


def test_renaming_finds_a_part_cluster_whose_number_moved(gallery, tmp_path):
    joined, parts = _inherited(tmp_path)
    moved = [_voice(0, name="이도윤", emb=[0.0, 1.0]), {**_first(parts[0]), "cid": 5}]     # 다시 식별해 번호가 바뀌었다
    _make_speakers(tmp_path, parts[0], moved)
    meetings.handle_name_speaker(joined, {"name": ["박서준"], "cid": ["0"]})
    assert [c["name"] for c in meetings.load_speakers(parts[0])["clusters"]] == ["이도윤", "박서준"]
    assert "김하늘" not in gallery() and gallery()["박서준"]["n"] == 2 and "이도윤" not in gallery()


def test_a_part_cluster_named_by_matching_alone_does_not_take_a_share(gallery, tmp_path):
    joined, parts = _inherited(tmp_path)
    _make_speakers(tmp_path, parts[0], [_voice(5, name="김하늘")])      # 다시 식별해 번호가 바뀌었고, 이름은 저절로 붙은 것이다
    meetings.handle_name_speaker(joined, {"name": ["박서준"], "cid": ["0"]})
    assert _first(parts[0])["name"] == "김하늘" and _first(parts[0])["registered"] is False
    assert gallery()["박서준"]["n"] == 1        # 등록한 적 없는 묶음이 몫을 더하면 뺄 때 짝이 안 맞는다


def test_renaming_does_not_guess_between_two_clusters_of_the_old_name(gallery, tmp_path):
    joined, parts = _inherited(tmp_path)
    two = [{**_first(parts[0]), "cid": 5}, _voice(6, name="김하늘")]
    _make_speakers(tmp_path, parts[0], two)
    meetings.handle_name_speaker(joined, {"name": ["박서준"], "cid": ["0"]})
    assert [c["name"] for c in meetings.load_speakers(parts[0])["clusters"]] == ["김하늘", "김하늘"]
    assert gallery()["김하늘"]["n"] == 1 and gallery()["박서준"]["n"] == 1        # 찾은 둘째 녹음의 몫만 옮겼다
