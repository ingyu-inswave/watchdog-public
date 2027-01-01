"""memos 저장 계층 — 왕복·id 검증·업로드·렌더·내비.

spec: specs/2026-08-14-voice-memo-track-design.md. meetings 실측 함정을 계승:
id 검증은 regex 직접 단언(load_meta 경유는 디렉터리 부재 OSError 로도 None 이
나와 가짜 그물이 된다 — meetings 재리뷰 변이 실측)."""
import importlib.util
import json
import os
import re
import shutil
import sys
import threading

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))   # 핵심 — 플러그인→핵심 import 는 허용

import pytest

import apprec
import config
import console
import meetings
import memos
import memounits
import thoughts
import thoughts_work
import tidy
import tracker
import ui
import went
from test_tidy import thought


def _use_tmp(monkeypatch, tmp_path):
    monkeypatch.setattr(memos, "MEMOS_DIR", str(tmp_path))


def test_create_memo_roundtrip(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("메모 본문입니다", "출근길 생각", "audio",
                            orig_name="음성 021.m4a", orig_encoding="utf-8")
    assert memos.ID_RE.match(mid)
    assert memos.read_text(mid, "raw.txt") == "메모 본문입니다"
    meta = memos.load_meta(mid)
    assert meta["title"] == "출근길 생각"
    assert meta["source"] == "audio"
    assert meta["status"] == "처리중"
    assert meta["source_key"] == "021"


def test_create_memo_empty_title_defaults(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("본문", "", "paste")
    assert memos.load_meta(mid)["title"] == "음성 메모"


def test_create_memo_same_second_no_overwrite(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(memos.time, "localtime",
                        lambda: (2026, 8, 14, 12, 0, 0, 4, 226, 0))
    a = memos.create_memo("본문 A", "t", "paste")
    b = memos.create_memo("본문 B", "t", "paste")
    assert a != b
    assert memos.read_text(a, "raw.txt") == "본문 A"
    assert memos.read_text(b, "raw.txt") == "본문 B"


def test_id_re_direct():
    # 경로 조작·trailing newline 거부 — `$` 앵커는 개행을 허용한다(\Z 필수)
    assert not memos.ID_RE.match("../../etc")
    assert not memos.ID_RE.match("20260814-101010\n")
    assert not memos.ID_RE.match("")
    assert memos.ID_RE.match("20260814-101010")
    assert memos.ID_RE.match("20260814-101010-abc-2")


def test_read_text_name_allowlist(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("본문", "t", "paste")
    assert memos.read_text(mid, "meta.json") is None
    assert memos.read_text(mid, "../meta.json") is None
    assert memos.read_text(mid, "notes.md") is None       # 아직 없음 → None


def test_handle_upload_empty_text_400(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    code, _html, loc = memos.handle_upload({"text": ["  "]})
    assert code == 400 and loc is None


def test_handle_upload_creates_and_launches(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    launched = []
    monkeypatch.setattr(memos, "launch", lambda mid: launched.append(mid))
    code, _html, loc = memos.handle_upload(
        {"text": ["본문"], "title": ["t"], "source": ["audio"],
         "orig_name": ["음성 5.m4a"]})
    assert code == 302 and loc.startswith("/memos/")
    assert launched == [loc[len("/memos/"):]]


def test_handle_upload_launch_failure_still_302(monkeypatch, tmp_path):
    """발사 실패가 저장을 잃게 하면 안 된다 — 상세의 🔁 재정리가 복구 수단."""
    _use_tmp(monkeypatch, tmp_path)
    def boom(mid):
        raise RuntimeError("ssh down")
    monkeypatch.setattr(memos, "launch", boom)
    code, _html, loc = memos.handle_upload({"text": ["본문"], "title": ["t"]})
    assert code == 302 and loc.startswith("/memos/")
    assert memos.load_meta(loc[len("/memos/"):]) is not None


def test_handle_upload_dedups_same_recording(monkeypatch, tmp_path):
    """인제스트 업로드 실패 재시도가 중복 메모를 만들지 않는다(?dup=1 회신 —
    인제스트가 성공과 구별해 ✅ 를 찍는 근거, meetings 리뷰 2R I5 와 동일)."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(memos, "launch", lambda mid: None)
    code, _h, loc = memos.handle_upload(
        {"text": ["본문"], "title": ["음성 7"], "orig_name": ["음성 7.m4a"]})
    assert code == 302
    first = loc[len("/memos/"):]
    code, _h, loc = memos.handle_upload(
        {"text": ["본문"], "title": ["음성 7"], "orig_name": ["음성 7 ✅.m4a"]})
    assert code == 302 and loc == f"/memos/{first}?dup=1"
    assert len(memos.list_memos()) == 1


def test_handle_rerun_resets_and_relaunches(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    launched = []
    monkeypatch.setattr(memos, "launch", lambda mid: launched.append(mid))
    mid = memos.create_memo("본문", "t", "paste")
    meta = memos.load_meta(mid)
    meta["status"] = "완료"
    memos._write_meta(mid, meta)
    code, _h, loc = memos.handle_rerun(mid)
    assert code == 302 and loc == f"/memos/{mid}"
    assert memos.load_meta(mid)["status"] == "처리중"
    assert launched == [mid]
    assert memos.handle_rerun("20990101-000000")[0] == 404


def test_handle_delete(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("본문", "t", "paste")
    code, _h, loc = memos.handle_delete(mid)
    assert code == 302 and loc == "/memos"
    assert not os.path.exists(os.path.join(str(tmp_path), mid))
    assert memos.handle_delete(mid)[0] == 404


def test_list_form_open_only_when_empty(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    assert '<details class="card" open>' in memos.render_list_page("tok")
    memos.create_memo("본문", "t", "paste")
    html = memos.render_list_page("tok")
    assert '<details class="card">' in html
    assert 'hourglass_top</span> 처리중' in html


def test_list_row_prefers_subject(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("본문", "음성 021", "audio")
    meta = memos.load_meta(mid)
    meta.update(status="완료", subject="배포 절차 개선 아이디어")
    memos._write_meta(mid, meta)
    html = memos.render_list_page("tok")
    assert ("배포 절차 개선 아이디어" in html
            and 'check_circle</span> 완료' in html)


def test_detail_refresh_only_before_notes(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("본문", "t", "paste")
    code, html = memos.render_detail_page(mid, "tok")
    assert code == 200 and 'http-equiv="refresh"' in html
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w",
              encoding="utf-8") as f:
        f.write("# 제목\n내용")
    # 재정리 중(처리중 + notes 있음)엔 갱신 금지 — 폼 입력 보호(meetings I2 계승)
    _code, html = memos.render_detail_page(mid, "tok")
    assert 'http-equiv="refresh"' not in html
    assert memos.render_detail_page("../../etc", "tok")[0] == 404


def test_prompt_contract():
    # 정리 세션 계약 — 용어집 적용·알림 줄 자리(조각이 절대경로 줄을 채운다)·
    # 액션 섹션 형식(라운드 2 이슈 카드 이식 호환 훅)
    assert "{glossary}" in memos.PROMPT  # 상태 뿌리의 용어집 경로로 채운다(이슈 #20204)
    assert "{notify_done}" in memos.PROMPT
    assert "## 액션 아이템" in memos.PROMPT
    assert "- [ ]" in memos.PROMPT


def test_launch_uses_opus_once_trusted_cwd(monkeypatch, tmp_path):
    from helpers import launch_from_registry
    import tracker
    _use_tmp(monkeypatch, tmp_path)
    (tmp_path / "repo").mkdir()
    conn = tracker.connect()
    launch_from_registry(monkeypatch, conn, tmp_path / "repo")   # 등록 저장소가 있어도 그리로 가지 않는다
    conn.close()
    import config
    cwd = config.NEUTRAL_DIR                  # 저장소 없는 세션 — 중립 작업 폴더(이슈 #20179)
    calls = {}
    def fake_run(prompt, seq, cwd="~", model=None, once=False, effort=None, sid="", picked=None, allow=None, shut=None):
        calls.update(prompt=prompt, cwd=cwd, model=model, once=once, effort=effort)
        return ("s", 0, "")
    monkeypatch.setattr(memos.dispatch, "run_claude", fake_run)
    mid = memos.create_memo("본문", 'me"mo', "paste")
    assert memos.launch(mid) == ("s", 0, "")
    assert calls["model"] == "opus" and calls["effort"] is None and calls["once"] is True
    conn = tracker.connect()
    for key, value in (("meetings.memo_model", "sonnet"), ("meetings.memo_effort", "high"),
                       ("meetings.tidy_model", "fable")):   # 메모는 제 칸만 읽는다
        conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES(?,?,'')", (key, value))
    conn.commit()
    conn.close()
    memos.launch(mid)
    assert (calls["model"], calls["effort"]) == ("sonnet", "high")
    assert calls["cwd"] == cwd
    assert f"/memos/{mid}" in calls["prompt"]
    # 제목의 쌍따옴표는 프롬프트 인용을 깨므로 벗겨져 들어간다
    assert 'me"mo' not in calls["prompt"] and 'titled "memo"' in calls["prompt"]
    assert memos.launch("20990101-000000") is None


def test_launch_refused_without_neutral_folder_trust(monkeypatch, tmp_path):
    """저장소 없는 세션이라 중립 작업 폴더에서 뜬다(이슈 #20179) — 거기서 못 띄우면 띄우지 않고 그 사유를 `run_claude` 실패
    튜플 꼴로 돌려준다(이슈 #1155)."""
    import helpers
    import repos
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)   # 등록 0 인 임시 DB 를 그대로 본다
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    _use_tmp(monkeypatch, tmp_path)
    calls = []
    monkeypatch.setattr(memos.dispatch, "run_claude", lambda *a, **kw: calls.append(1) or ("s", 0, ""))
    mid = memos.create_memo("본문", "memo", "paste")
    name, rc, out = memos.launch(mid)
    assert (name, rc, calls) == ("", 1, [])
    assert out.startswith("중립 작업 폴더의 폴더 신뢰가 없다")


def test_memos_absorbed_out_of_records_subnav():
    """메모는 이슈 #354 에서 회의록 서브탭을 떠나 인박스로 흡수됐다(텍스트
    메모 = 조각) — 되돌아오면 이 테스트가 잡는다. 음성 메모 인입은 그대로
    /meetings 트랙이 받으므로 이 화면(memos.py)의 렌더·업로드 자체는
    안 건드린다 — 서브탭 등재만 뺐다."""
    assert "/memos" not in [p for p, _l, _ic in ui.SUBNAV["/docs"]]
    # 하단 탭 도착지는 서브탭 첫 칸이다(`ui.group_root`, 판 E) — 회의록이 그 칸이다
    assert ui.SUBNAV["/docs"][0][0] == "/meetings"


def test_memos_upload_keeps_default_post_cap():
    # 10분 발화 전사 ≈ 10KB — /meetings/upload 의 2MB 특례가 필요 없다
    assert console.post_max_bytes("/memos/upload") == 64 * 1024


def test_cross_track_dedup_both_directions(monkeypatch, tmp_path):
    """재시도 사이 ffprobe 결과가 뒤집혀 트랙이 바뀌어도 이중 등록되지 않는다
    (독립 리뷰 Important — dedup 대각선 사각. 자기 트랙 우선, 상대 트랙 후순)."""
    import meetings
    _use_tmp(monkeypatch, tmp_path / "m1")
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "m2"))
    monkeypatch.setattr(memos, "launch", lambda mid: None)
    launched = []
    monkeypatch.setattr(meetings, "launch", lambda mid: launched.append(mid))
    # 1차 회의록으로 들어간 녹음 → 재시도가 메모 트랙으로 와도 기존 회의로 합침
    _c, _h, loc = meetings.handle_upload(
        {"text": ["본문"], "title": ["음성 9"], "orig_name": ["음성 9.m4a"]})
    first = loc[len("/meetings/"):]
    code, _h, loc = memos.handle_upload(
        {"text": ["본문"], "title": ["음성 9"], "orig_name": ["음성 9 ✅.m4a"]})
    assert code == 302 and loc == f"/meetings/{first}?dup=1"
    assert memos.list_memos() == []
    # 역방향: 1차 메모 → 재시도가 회의록 트랙으로 오면 기존 메모로 합침
    _c, _h, loc = memos.handle_upload(
        {"text": ["본문"], "title": ["음성 10"], "orig_name": ["음성 10.m4a"]})
    mfirst = loc[len("/memos/"):]
    code, _h, loc = meetings.handle_upload(
        {"text": ["본문"], "title": ["음성 10"], "orig_name": ["음성 10 ✅.m4a"]})
    assert code == 302 and loc == f"/memos/{mfirst}?dup=1"
    assert len(meetings.list_meetings()) == 1      # 음성 9 건뿐
    assert launched == [first]                     # dup 경로에선 발사 없음


_ACTION_NOTES = """# 정리 제목

본문 한 줄.

## 액션 아이템

- [ ] 개발 슬롯 두 개 정리
- [ ] (본인) 인증서 갱신 신청
"""


def _done(monkeypatch, tmp_path, notes, title="회고 메모", source="audio", **more):
    """정리가 끝난 메모 하나."""
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("원문", title, source)
    memos._write_meta(mid, dict(memos.load_meta(mid), status="완료", **more))
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(notes)
    return mid


def _memo_with_actions(monkeypatch, tmp_path):
    return _done(monkeypatch, tmp_path, _ACTION_NOTES)


def test_옛_주소는_그대로_담는다(monkeypatch, tmp_path):
    import tracker
    mid = _memo_with_actions(monkeypatch, tmp_path)
    code, _h, loc = memos.handle_to_issues(mid, {"pick": ["0"]})
    assert loc == f"/memos/{mid}"
    conn = tracker.connect()
    try:
        taken = memos._taken_idx_map(conn, mid)
        iid = taken["0"]
        issue = tracker.get(conn, iid)
    finally:
        conn.close()
    assert issue["title"] == "개발 슬롯 두 개 정리"
    assert issue["source"] == f"memo:{mid}#0"
    assert "메모: 회고 메모" in issue["body"]      # 출처 박제(삭제 대비)
    # 같은 항목 재제출은 taken 필터가 거른다
    memos.handle_to_issues(mid, {"pick": ["0"]})
    conn = tracker.connect()
    try:
        assert len(tracker.by_source_prefix(conn, f"memo:{mid}#")) == 1
    finally:
        conn.close()


def test_to_issues_bundle_one(monkeypatch, tmp_path):
    import tracker
    mid = _memo_with_actions(monkeypatch, tmp_path)
    memos.handle_to_issues(mid, {"pick": ["0", "1"], "mode": ["one"]})
    conn = tracker.connect()
    try:
        srcs = tracker.by_source_prefix(conn, f"memo:{mid}#")
        assert list(srcs) == [f"memo:{mid}#0,1"]
        issue = tracker.get(conn, next(iter(srcs.values())))
    finally:
        conn.close()
    assert "액션 2건" in issue["title"]
    assert "- 개발 슬롯 두 개 정리" in issue["body"]
    assert "- (본인) 인증서 갱신 신청" in issue["body"]


# ── 메모 상세의 주제 행(이슈 #20856) ─────────────────────────────────────────

_DETAIL = """# 화면 이야기

앞머리 **한 줄**.

## 제목이 잘린다
- 두 줄까지
- 그 뒤는 점

## 알림이 겹친다
글이다

## 액션 아이템

- [ ] (본인) 인증서 갱신 신청
- [x] 끝난 일
"""


def _main(html):
    """본문 — 셸의 머리와 이 화면의 스크립트를 뺀다."""
    return html[html.index('<div class="th '):].split("<script", 1)[0]


def _rows(html):
    """행마다 (uid, 고를 수 있나, 그 행의 HTML)."""
    return [(m.group(1), m.group(2) == "1", m.group(0))
            for m in re.finditer(r'<article [^>]*?data-rid="([^"]+)" data-kind="unit" data-pick="(\d)".*?</article>', html, re.S)]


def _uid(mid, key):
    return memounits.uid(mid, key)


def test_절마다_이슈로가_선다(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, _DETAIL, subject="화면 이야기")
    code, html = memos.render_detail_page(mid, "tok")
    assert code == 200 and f'data-keep="memo-{mid}"' in html and 'data-th-list' in html
    topics = [r for r in _rows(html) if "th-u todo" not in r[2]]
    assert [r[0] for r in topics] == [_uid(mid, "제목이 잘린다"), _uid(mid, "알림이 겹친다")]
    assert all(can and 'data-do="issue"' in row and 'name="pick"' in row for _u, can, row in topics)
    # 주제의 글은 접지 않고 markdown 으로 다 보이고, 절 앞의 글은 행 위에 그대로 있다
    assert "<li>두 줄까지</li>" in topics[0][2]
    assert html.index("앞머리 <b>한 줄</b>") < html.index('data-th-list')
    assert "data-th-bar" in html and 'data-do="issueall"' in html and "function" in html.split("<script>", 1)[1]
    assert "액션 아이템 → 이슈" not in html and "/to-issues" not in html
    assert "메모에서 보기" not in _main(html)


def test_할일도_같은_행이다(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, _DETAIL)
    html = memos.render_detail_page(mid, "tok")[1]
    todos = [r for r in _rows(html) if "th-u todo" in r[2]]
    assert [r[0] for r in todos] == [_uid(mid, "todo:인증서 갱신 신청"), _uid(mid, "todo:끝난 일")]
    assert all(can and 'data-do="issue"' in row for _u, can, row in todos)
    assert "담당: 본인" in todos[0][2] and "메모에 완료 표시" not in todos[0][2]
    assert "메모에 완료 표시" in todos[1][2]
    assert "할 일 2" in html
    assert "[ ]" not in _main(html)


def test_액션_절의_다른_글은_남는다(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, "## 주제\n글\n\n## 액션 아이템\n\n- [ ] 할 일 하나\n\n담당은 다음 주에 정한다\n")
    html = memos.render_detail_page(mid, "tok")[1]
    assert "담당은 다음 주에 정한다" in html


def test_이미_담은_할일은_번호가_선다(monkeypatch, tmp_path):
    """옛 할 일 카드로 담은 것(출처 `memo:<mid>#<번호>`)도 행에 번호가 선다."""
    mid = _memo_with_actions(monkeypatch, tmp_path)
    memos.handle_to_issues(mid, {"pick": ["0"]})
    conn = tracker.connect()
    try:
        iid = memos._taken_idx_map(conn, mid)["0"]
    finally:
        conn.close()
    html = memos.render_detail_page(mid, "tok")[1]
    rows = {u: (can, row) for u, can, row in _rows(html)}
    can, row = rows[_uid(mid, "todo:개발 슬롯 두 개 정리")]
    assert not can and f'href="/issues/{iid}"' in row and 'name="pick"' not in row and 'data-do="issue"' not in row
    assert rows[_uid(mid, "todo:인증서 갱신 신청")][0]


def test_일_아님은_되돌리기가_선다(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, _DETAIL)
    meta = memos.load_meta(mid)
    unit = next(u for u in went.of_memo(mid) if u.key == "알림이 겹친다")
    went.add([went.row(mid, meta, unit, "off")])
    html = memos.render_detail_page(mid, "tok")[1]
    can, row = {u: (c, r) for u, c, r in _rows(html)}[_uid(mid, "알림이 겹친다")]
    assert not can and 'data-do="on"' in row and "일 아님" in row and "글이다" in row


@pytest.mark.parametrize("source", ["audio", "paste", "app"])
def test_절_없는_메모는_한_행(monkeypatch, tmp_path, source):
    mid = _done(monkeypatch, tmp_path, "# 제목\n액션 없는 메모\n", source=source, subject="배포 생각")
    html = memos.render_detail_page(mid, "tok")[1]
    assert [r[0] for r in _rows(html)] == [_uid(mid, "*")]
    row = _rows(html)[0][2]
    assert "배포 생각" in row and "액션 없는 메모" in row and 'data-do="issue"' in row
    assert "액션 아이템" not in _main(html)
    # 행의 제목은 메모의 제목이라 `# ` 줄은 행 위에 남긴다
    assert re.search(r"<h(\d)[^>]*>제목</h\1>", _above(html))


def _above(html):
    """행 목록 위의 것."""
    return _main(html).split("data-th-list")[0]


@pytest.mark.parametrize("notes", ["#  배포 생각 \n본문이다\n", "# 배포 생각\n\n## 주제\n글\n",
                                   "# 배포 생각\n\n## 액션 아이템\n- [ ] 할 일\n"])
def test_카드_제목과_같은_머리글_한_줄은_안_그린다(monkeypatch, tmp_path, notes):
    mid = _done(monkeypatch, tmp_path, notes, subject="배포 생각")
    html = memos.render_detail_page(mid, "tok")[1]
    assert '<div class="card">' not in _above(html) and "data-th-list" in html


def test_머리글에_다른_줄이_있으면_다_보인다(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, "# 배포 생각\n앞머리\n\n## 주제\n글\n", subject="배포 생각")
    above = _above(memos.render_detail_page(mid, "tok")[1])
    assert "배포 생각</h" in above and "앞머리" in above


def test_둘째_액션_절의_할_일은_한_번만_선다(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, "## 주제\n글\n\n## 액션 아이템\n- [ ] 첫째 것\n\n## 액션 아이템\n- [ ] 둘째 것\n\n덧붙인 말\n")
    main = _main(memos.render_detail_page(mid, "tok")[1])
    assert [r[0] for r in _rows(main + "<script") if "th-u todo" in r[2]] == [_uid(mid, "todo:첫째 것"), _uid(mid, "todo:둘째 것")]
    below = main.split("</section>")[1]
    assert "덧붙인 말" in below and "둘째 것" not in below


def test_카드_제목은_메모_제목(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, _DETAIL, title="아이디어 2건", source="quick", subject="화면 이야기")
    html = memos.render_detail_page(mid, "tok")[1]
    assert '<span class="card-title">화면 이야기</span>' in html
    assert re.search(r'<p class="meta">아이디어 2건 · ', html)


def test_삭제를_묻는_글에_번호(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, _DETAIL)
    ask = lambda: re.search(r'onsubmit="return confirm\(\'([^\']*)\'\)"', memos.render_detail_page(mid, "tok")[1]).group(1)  # noqa: E731
    assert ask() == "이 메모를 삭제할까요? 되돌릴 수 없습니다"
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "제목이 잘린다", size="S", src=("ingest", "시험"))
    finally:
        conn.close()
    meta = memos.load_meta(mid)
    went.add([went.row(mid, meta, went.of_memo(mid)[0], "issue", issue=iid)])
    assert ask() == f"이 메모를 삭제할까요? 되돌릴 수 없습니다. 이미 만든 이슈 #{iid} 는 남습니다"


def test_앞_글에서_이슈가_된_것(monkeypatch, tmp_path):
    old = _done(monkeypatch, tmp_path, _DETAIL)
    new = memos.create_memo("원문", "회고 메모", "quick", extra={"redo_of": old})
    memos._write_meta(new, dict(memos.load_meta(new), status="완료"))
    with open(os.path.join(str(tmp_path), new, "notes.md"), "w", encoding="utf-8") as f:
        f.write("## 새 주제\n글\n")
    assert "앞 글에서" not in _main(memos.render_detail_page(new, "tok")[1])
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "앞 이슈", size="S", src=("ingest", "시험"))
    finally:
        conn.close()
    went.add([went.row(old, memos.load_meta(old), went.of_memo(old)[0], "issue", issue=iid)])
    html = memos.render_detail_page(new, "tok")[1]
    assert f'앞 글에서 이미 이슈가 된 것 <a href="/issues/{iid}">#{iid}</a>' in html


def test_조각만_받는다(monkeypatch, tmp_path):
    mid = _done(monkeypatch, tmp_path, _DETAIL)
    code, html = memos.render_detail_page(mid, "tok", frag=True)
    assert code == 200 and html.startswith('<div class="th') and "data-reader=" in html and 'data-do="issue"' in html
    assert "<html" not in html and "<script" not in html and "<style" not in html and "card-title" not in html
    spec = importlib.util.spec_from_file_location("wdplugin_meetings_memo", os.path.join(_PLUGIN, "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    path = f"/memos/{mid}"
    got = plugin._memo_get(path, {"frag": ["1"]}, "tok")
    assert got[0] == 200 and got[1].startswith('<div class="th') and "<html" not in got[1]
    assert "<html" in plugin._memo_get(path, {}, "tok")[1]


def test_안_끝난_메모의_화면은_그대로(monkeypatch, tmp_path):
    mid = _memo_with_actions(monkeypatch, tmp_path)
    memos._write_meta(mid, dict(memos.load_meta(mid), status="처리중"))
    monkeypatch.setattr(memos.meetings, "_live_run_labels", lambda: set())
    html = memos.render_detail_page(mid, "tok")[1]
    assert 'id="th"' not in html and "본문 한 줄" in html and "액션 아이템 → 이슈" not in html
    assert memos.render_detail_page(mid, "tok", frag=True) == (200, "")


def test_기록을_못_읽어도_본문은_산다(monkeypatch, tmp_path):
    """DB 예외가 새면 메모 본문까지 통째로 500 이 된다 — 행은 단추 없이 서고 그렇다고 말한다."""
    import sqlite3
    mid = _memo_with_actions(monkeypatch, tmp_path)

    def boom(path=None):
        raise sqlite3.OperationalError("disk full")
    monkeypatch.setattr(memos.tracker, "connect", boom)
    code, html = memos.render_detail_page(mid, "tok")
    page = _main(html)
    assert code == 200 and "본문 한 줄" in page and thoughts_work.BROKEN in page and 'data-broken="1"' in page
    assert page.index(thoughts_work.BROKEN) < page.index("data-th-list")
    assert 'data-do="issue"' not in page and 'name="pick"' not in page


def test_행을_못_그려도_본문은_산다(monkeypatch, tmp_path):
    mid = _memo_with_actions(monkeypatch, tmp_path)

    def boom(*a, **kw):
        raise RuntimeError("그리기 실패")
    monkeypatch.setattr(thoughts_work, "detail", boom)
    code, html = memos.render_detail_page(mid, "tok")
    assert code == 200 and "주제 행을 그리지 못했다" in html and "본문 한 줄" in html


def test_to_issues_post_shows_db_failure(monkeypatch, tmp_path):
    """핸들러의 DB 실패는 화면으로 — 500 으로 접히면 폰에서 고른 선택이 소리
    없이 사라진다(meetings 리뷰 I3 이식, 변이 실측으로 그물 공백 확인된 건)."""
    import sqlite3 as sq
    mid = _memo_with_actions(monkeypatch, tmp_path)
    def boom(path=None):
        raise sq.OperationalError("database is locked")
    monkeypatch.setattr(memos.tracker, "connect", boom)
    code, html, loc = memos.handle_to_issues(mid, {"pick": ["0"]})
    assert code == 200 and loc is None
    assert "이슈로 담지 못했다" in html and "database is locked" in html


def test_to_issues_single_then_bundle_no_overlap(monkeypatch, tmp_path):
    """단건 #0 담김 후 묶음 #0,1 제출 — 문자열이 달라 DB 유니크가 못 막는
    경우로, taken 전개 필터가 존재하는 이유다(리뷰 변이 실측). 겹친 #0 은
    걸러지고 #1 만 단건으로 담긴다(1건 묶음은 each 와 동일)."""
    import tracker
    mid = _memo_with_actions(monkeypatch, tmp_path)
    memos.handle_to_issues(mid, {"pick": ["0"]})
    memos.handle_to_issues(mid, {"pick": ["0", "1"], "mode": ["one"]})
    conn = tracker.connect()
    try:
        srcs = tracker.by_source_prefix(conn, f"memo:{mid}#")
    finally:
        conn.close()
    assert set(srcs) == {f"memo:{mid}#0", f"memo:{mid}#1"}   # 묶음 키 없음
    assert len(set(srcs.values())) == 2                       # 이슈도 정확히 2건


def test_memo_prompt_notifies_with_the_core_command(monkeypatch, tmp_path):
    """메모 정리 세션의 알림 줄은 늘 관제소의 `bin/notify` 다 — 가둔 세션에서는 플러그인이 끼운 줄이 막힌다(이슈 #20882). `<subject>` 는 세션이 채운다."""
    import prompt_pieces
    from config import OPS_SVC_BASE
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(prompt_pieces, "PIECES", {})
    mid = memos.create_memo("본문", "음성 021", "paste")
    url = f"{OPS_SVC_BASE}/memos/{mid}"
    calls = []
    monkeypatch.setattr(memos.dispatch, "run_claude",
                        lambda prompt, seq, **kw: calls.append(prompt) or ("s", 0, ""))
    memos.launch(mid)
    # 세션이 받는 꼴 — 실행기가 채운다(이슈 #1153)
    assert f'{config.CLI_BIN}/notify "메모 정리: <subject>" --url "{url}"' in prompt_pieces.fill_machine(calls[0])
    assert "phone-say" not in calls[0]
    prompt_pieces.add([("notify_cmd", lambda msg, url="", alert=False: f"SAY[{url}] {msg}")])
    memos.launch(mid)
    assert calls[1] == calls[0]


def test_detail_says_the_swapped_value(monkeypatch, tmp_path):
    """고른 모델·effort 를 바꿔 띄웠으면 메모 머리에서 읽힌다(이슈 #20644)."""
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("본문", "t", "paste")
    meta = memos.load_meta(mid)
    meta["run"] = {"label": "s", "at": 0, "rc": 0, "note": "x <모델> 로 띄웠다"}
    memos._write_meta(mid, meta)
    _code, html = memos.render_detail_page(mid, "tok")
    assert "x &lt;모델&gt; 로 띄웠다" in html


# ── 이슈 #20743 — 허용 규칙과 「정리 실패」 ──────────────


def test_launch_carries_allow_rules(monkeypatch, tmp_path):
    import prompt_pieces
    _use_tmp(monkeypatch, tmp_path)
    seen = {}
    monkeypatch.setattr(memos.dispatch, "run_claude", lambda prompt, seq, **kw: seen.update(kw, prompt=prompt) or ("s", 0, ""))
    for source in ("audio", "quick"):
        mid = memos.create_memo("본문", source, source)
        memos.launch(mid)
        allow, d = seen["allow"], tmp_path / mid
        assert f"Read(/{d}/**)" in allow and f"Edit(/{d}/**)" in allow and f"Read(/{memos.meetings.GLOSSARY})" in allow
        cmd = prompt_pieces.fill_machine(seen["prompt"]).split("Run: ")[1].split()[0]
        assert f"Bash({cmd}:*)" in allow
        assert seen["shut"] == [str(d)] and f"cat {memos.meetings.GLOSSARY}" in seen["prompt"]


def _dead_memo(monkeypatch, tmp_path, live=()):
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(memos.meetings, "ONCE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr(memos.meetings, "_live_run_labels", lambda: set(live))
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "once-subexec-1-x.log").write_text("읽을 **권한**이 없다 <i>\n", encoding="utf-8")
    mid = memos.create_memo("본문", "음성 001", "audio")
    memos._write_meta(mid, dict(memos.load_meta(mid), run={"label": "subexec-1-x", "at": 1, "rc": 0}))
    return mid


def test_dead_tidy_shows_failure_and_reason(monkeypatch, tmp_path):
    """세션이 끝났는데 완료가 아니면 「정리 실패」와 세션의 마지막 말이 서고, 30초 갱신은 멈춘다."""
    mid = _dead_memo(monkeypatch, tmp_path)
    _code, html = memos.render_detail_page(mid, "tok")
    assert "정리 실패" in html and "처리중" not in html and "정리 중 —" not in html and "30초 갱신" not in html
    assert "읽을 <b>권한</b>이 없다 &lt;i&gt;" in html
    listed = memos.render_list_page("tok")
    assert "정리 실패" in listed and "처리중" not in listed


def test_live_tidy_is_still_working(monkeypatch, tmp_path):
    mid = _dead_memo(monkeypatch, tmp_path, live=("subexec-1-x",))
    _code, html = memos.render_detail_page(mid, "tok")
    assert "처리중" in html and "정리 실패" not in html and "30초 갱신" in html
    assert "처리중" in memos.render_list_page("tok")


def test_failed_retidy_keeps_the_old_notes(monkeypatch, tmp_path):
    mid = _dead_memo(monkeypatch, tmp_path)
    (tmp_path / mid / "notes.md").write_text("# 앞서 정리한 글\n", encoding="utf-8")
    _code, html = memos.render_detail_page(mid, "tok")
    assert "정리 실패" in html and "앞서 정리한 글" in html


def test_done_memo_never_reads_the_process_table(monkeypatch, tmp_path):
    """완료만 있는 목록과 상세는 `/proc` 을 훑지 않는다."""
    _use_tmp(monkeypatch, tmp_path)
    monkeypatch.setattr(memos.meetings, "_live_run_labels", lambda: (_ for _ in ()).throw(AssertionError("훑었다")))
    mid = memos.create_memo("본문", "t", "audio")
    memos._write_meta(mid, dict(memos.load_meta(mid), status="완료"))
    assert "완료" in memos.render_list_page("tok") and memos.render_detail_page(mid, "tok")[0] == 200


# ── 주제가 어디로 간 메모의 재정리와 지우기(이슈 #20856) ────────────────────────

_TOPICS = "# 폰\n\n## 제목이 잘린다\n두 줄까지\n\n## 알림이 겹친다\n글\n"


def _tidied(monkeypatch, tmp_path, source="quick", **more):
    """정리가 끝난 메모 하나. (mid, rid, 띄운 mid 목록)."""
    _use_tmp(monkeypatch, tmp_path / "memos")
    launched = []
    monkeypatch.setattr(memos, "launch", lambda mid: launched.append(mid))
    rid = ""
    if source == "quick":
        rid = thought("생각")
        more = {"thoughts": [rid], "source_key": "", "who": "edge03", "who_kind": "acct", **more}
    mid = memos.create_memo("원문", "아이디어 1건", source, extra=more)
    if rid:
        thoughts.add_memo(rid, mid, "edge03")
    _finish(mid)
    return mid, rid, launched


def _finish(mid):
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(_TOPICS)
    memos._write_meta(mid, dict(memos.load_meta(mid), status="완료"))


def _gone(mid, act="off"):
    """첫 주제를 어디로 보낸다. 이슈면 그 번호를 준다."""
    more = {}
    if act == "issue":
        conn = tracker.connect()
        try:
            more = {"issue": tracker.create(conn, "제목이 잘린다", size="S")}
        finally:
            conn.close()
    elif act == "into":
        more = {"into": "20260101-000000"}
        os.makedirs(os.path.join(memos.MEMOS_DIR, more["into"]), exist_ok=True)      # 묶은 메모가 있어야 묶은 것이다
    went.add([went.row(mid, memos.load_meta(mid), went.of_memo(mid)[0], act, **more)])
    return more.get("issue")


def _view():
    conn = tracker.connect()
    try:
        return went.view(conn)
    finally:
        conn.close()


def _bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _ledger():
    return os.path.join(thoughts.QUICK_DIR, "went.json")


@pytest.mark.parametrize("act", ["issue", "into", "off"])
def test_간_주제가_있으면_재정리가_새_메모다(act, monkeypatch, tmp_path):
    mid, rid, launched = _tidied(monkeypatch, tmp_path)
    _gone(mid, act)
    notes = os.path.join(memos.MEMOS_DIR, mid, "notes.md")
    before, meta = _bytes(notes), memos.load_meta(mid)
    code, _h, loc = memos.handle_rerun(mid)
    new = loc.removeprefix("/memos/")
    assert code == 302 and new != mid and launched == [new]
    assert _bytes(notes) == before and memos.load_meta(mid) == meta
    got = memos.load_meta(new)
    assert {k: got[k] for k in ("title", "source", "thoughts", "who", "who_kind")} == {
        k: meta[k] for k in ("title", "source", "thoughts", "who", "who_kind")}
    assert (got["status"], got["source_key"]) == ("처리중", "")
    assert memos.read_text(new, "raw.txt") == "원문"
    assert [m["mid"] for m in thoughts.load_meta(rid)["memos"]] == [mid, new]


def test_올린_글_메모도_새_메모가_되고_중복_거르기는_앞_메모를_가리킨다(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path / "memos")
    monkeypatch.setattr(memos, "launch", lambda mid: None)
    mid = memos.create_memo("원문", "회의 뒤", "audio", orig_name="음성 021.m4a", orig_encoding="utf-8")
    _finish(mid)
    _gone(mid)
    new = memos.handle_rerun(mid)[2].removeprefix("/memos/")
    got = memos.load_meta(new)
    assert (got["source"], got["orig_name"], got["orig_encoding"], got["source_key"]) == ("audio", "음성 021.m4a", "utf-8", "")
    assert "thoughts" not in got and memos.find_by_source("021") == mid


def test_새_메모가_다_써지면_남은_주제가_묶어_정리함(monkeypatch, tmp_path):
    mid, _rid, launched = _tidied(monkeypatch, tmp_path)
    _gone(mid)
    new = memos.handle_rerun(mid)[2].removeprefix("/memos/")
    first, second = went.of_memo(mid)
    assert went.settle() == 0 and _view().of(mid, second) is None
    # 새 메모의 정리가 지면 그 메모를 고쳐 쓰고 기다리던 것은 남는다
    _fail(new)
    assert memos.handle_rerun(new)[2] == f"/memos/{new}" and launched == [new, new]
    _finish(new)
    assert went.settle() == 1
    view = _view()
    assert (view.of(mid, first)["act"], view.of(mid, second)["act"], view.of(mid, second)["into"]) == ("off", "into", new)


def test_간_주제가_없으면_고쳐_쓴다(monkeypatch, tmp_path):
    mid, _rid, launched = _tidied(monkeypatch, tmp_path)
    assert memos.handle_rerun(mid) == (302, "", f"/memos/{mid}")
    assert launched == [mid] and memos.load_meta(mid)["status"] == "처리중" and len(memos.list_memos()) == 1
    assert not os.path.exists(_ledger())


def _untouched(mid, rid, launched):
    assert launched == [] and [m["id"] for m in memos.list_memos()] == [mid]
    assert memos.load_meta(mid)["status"] == "완료"
    assert [m["mid"] for m in thoughts.load_meta(rid)["memos"]] == [mid]


def test_기록이_깨졌으면_재정리하지_않는다(monkeypatch, tmp_path):
    mid, rid, launched = _tidied(monkeypatch, tmp_path)
    with open(_ledger(), "wb") as f:
        f.write(b"{not json")
    code, body, loc = memos.handle_rerun(mid)
    assert (code, loc) == (200, None) and "기록을 읽지 못해 바꾸지 않았다" in body
    assert _bytes(_ledger()) == b"{not json"
    _untouched(mid, rid, launched)


def test_새_메모를_만든_뒤_기록이_깨지면_새_메모를_걷는다(monkeypatch, tmp_path):
    mid, rid, launched = _tidied(monkeypatch, tmp_path)
    _gone(mid)

    def boom(new, rows):
        raise went.Broken("깨짐")
    monkeypatch.setattr(went, "wait", boom)
    code, body, loc = memos.handle_rerun(mid)
    assert (code, loc) == (200, None) and "기록을 읽지 못해 바꾸지 않았다" in body
    _untouched(mid, rid, launched)


def test_원문이_없으면_빈_새_메모를_만들지_않는다(monkeypatch, tmp_path):
    mid, rid, launched = _tidied(monkeypatch, tmp_path)
    _gone(mid)
    os.remove(os.path.join(memos.MEMOS_DIR, mid, "raw.txt"))
    code, body, loc = memos.handle_rerun(mid)
    assert (code, loc) == (200, None) and "원문이 없어 재정리하지 않았다" in body and "없는 메모다" not in body
    _untouched(mid, rid, launched)


def test_메모를_지워도_이슈_기록은_남는다(monkeypatch, tmp_path):
    mid, _rid, _launched = _tidied(monkeypatch, tmp_path)
    iid = _gone(mid, "issue")
    new = memos.handle_rerun(mid)[2].removeprefix("/memos/")
    with open(_ledger(), encoding="utf-8") as f:
        assert list(json.load(f)["wait"]) == [new]
    assert memos.handle_delete(new)[0] == 302
    with open(_ledger(), encoding="utf-8") as f:
        assert json.load(f)["wait"] == {}
    assert memos.handle_delete(mid)[0] == 302
    assert [r["mid"] for r in _view().from_issue(iid)] == [mid]


def test_기록이_깨져도_메모는_지워진다(monkeypatch, tmp_path):
    mid, _rid, _launched = _tidied(monkeypatch, tmp_path)
    with open(_ledger(), "wb") as f:
        f.write(b"{not json")
    assert memos.handle_delete(mid)[0] == 302
    assert memos.load_meta(mid) is None and _bytes(_ledger()) == b"{not json"


@pytest.mark.parametrize("source,marks", [
    ("audio", {"rec_size": 4321}),
    ("app", {"rec_at": "261226_143200", "rec_size": 4321, "rec_name": "261226_143200.m4a"})])
def test_새_메모가_녹음의_표지를_옮긴다(source, marks, monkeypatch, tmp_path):
    """빠지면 같은 초의 다른 녹음을 이미 옮긴 것으로 치고, 늦게 온 사본은 글이 둘이 된다."""
    _use_tmp(monkeypatch, tmp_path / "memos")
    monkeypatch.setattr(memos, "launch", lambda mid: None)
    mid = memos.create_memo("원문", "회의 뒤", source, orig_name="a1-261226_143200.m4a", extra=marks)
    _finish(mid)
    _gone(mid)
    new = memos.handle_rerun(mid)[2].removeprefix("/memos/")
    got = memos.load_meta(new)
    assert new != mid and {k: got.get(k) for k in marks} == marks
    assert set(marks) <= set(apprec.DOC_MARKS) == set(apprec.doc_marks({"src": "quick", "at": "", "size": 1, "name": ""}))


def test_도는_새_메모가_있으면_다시_눌러도_하나다(monkeypatch, tmp_path):
    mid, _rid, launched = _tidied(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    _gone(mid)
    first = memos.handle_rerun(mid)[2]
    new = first.removeprefix("/memos/")
    assert memos.load_meta(new)["redo_of"] == mid
    assert memos.handle_rerun(mid)[2] == first and launched == [new] and len(memos.list_memos()) == 2
    # 졌거나 다 된 뒤에 누르면 또 새로 만든다
    memos._write_meta(new, dict(memos.load_meta(new), run={"rc": 1}))
    second = memos.handle_rerun(mid)[2].removeprefix("/memos/")
    assert second not in (mid, new) and launched == [new, second]
    _finish(second)
    third = memos.handle_rerun(mid)[2].removeprefix("/memos/")
    assert third not in (mid, new, second) and len(memos.list_memos()) == 4


def test_겹쳐_눌러도_새_메모는_하나다(monkeypatch, tmp_path):
    mid, _rid, launched = _tidied(monkeypatch, tmp_path)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    _gone(mid)
    create, entered, release = memos.create_memo, threading.Event(), threading.Event()

    def slow(*a, **k):
        entered.set()
        release.wait(5)
        return create(*a, **k)
    monkeypatch.setattr(memos, "create_memo", slow)
    got = []
    one, two = (threading.Thread(target=lambda: got.append(memos.handle_rerun(mid))) for _ in range(2))
    one.start()
    assert entered.wait(5)
    two.start()
    two.join(0.5)               # 첫 누름이 메모를 만드는 동안 둘째는 기다린다
    release.set()
    one.join(5)
    two.join(5)
    assert len(got) == 2 and got[0] == got[1] and len(launched) == 1 and len(memos.list_memos()) == 2


def _waiting():
    with open(_ledger(), encoding="utf-8") as f:
        return list(json.load(f)["wait"])


def test_기다릴_것을_먼저_적고_띄우며_띄우다_져도_남는다(monkeypatch, tmp_path):
    mid, _rid, _launched = _tidied(monkeypatch, tmp_path)
    _gone(mid)
    seen = []

    def boom(new):
        seen.append((new, _waiting()))
        raise RuntimeError("tmux down")
    monkeypatch.setattr(memos, "launch", boom)
    code, _h, loc = memos.handle_rerun(mid)
    new = loc.removeprefix("/memos/")
    assert code == 302 and new != mid and seen == [(new, [new])]
    assert _waiting() == [new] and memos.load_meta(new)


def test_녹음에_적다가_지면_모두_걷는다(monkeypatch, tmp_path):
    mid, rid, launched = _tidied(monkeypatch, tmp_path)
    _gone(mid)
    seen = []

    def boom(r, new, who):
        seen.append(_waiting() == [new])
        raise OSError(28, "disk")
    monkeypatch.setattr(thoughts, "add_memo", boom)
    with pytest.raises(OSError):
        memos.handle_rerun(mid)
    assert seen == [True] and _waiting() == []      # 녹음보다 기다릴 것을 먼저 적는다
    _untouched(mid, rid, launched)


# ── 녹음에서 이슈 글, 묶어 정리 (이슈 #20856 판 2) ─────────────────────────


@pytest.fixture
def prompts(monkeypatch):
    out = []
    monkeypatch.setattr(memos.dispatch, "run_claude", lambda prompt, seq, **kw: out.append(prompt) or ("s", 0, ""))
    return out


def _press(ids, once, **kw):
    return tidy.start(ids, tidy.reader()["key"], once, **kw)


def test_one_memo_uses_its_own_prompt_and_link(prompts):
    mid = _press([thought("생각")], "a", one=True)
    assert "took back entirely is left out" in " ".join(memos.PROMPT_ONE.split())
    assert "exactly one" in prompts[0] and "several short voice recordings" not in prompts[0]
    assert '"이슈 글이 됐다: <subject>"' in prompts[0] and f'/thoughts?make={mid}"' in prompts[0]


def test_bundle_notice(prompts):
    one = _press([thought("생각")], "a")
    assert '"메모 정리: <subject>"' in prompts[0] and f'/memos/{one}"' in prompts[0]
    two = _press([thought("둘"), thought("또", "261226_150000")], "b")
    assert '"묶어 정리했다: <subject>"' in prompts[1] and f'/memos/{two}"' in prompts[1] and "?make=" not in prompts[1]
    mixed = _press([thought("셋", "261226_160000"), _topic()[1]], "c")
    assert '"묶어 정리했다: <subject>"' in prompts[2] and f'/memos/{mixed}"' in prompts[2]


def _topic():
    mid = memos.create_memo("원문", "t", "quick", extra={"thoughts": [], "at": 1})
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# t\n\n## 주제\n글\n")
    memos._write_meta(mid, dict(memos.load_meta(mid), status="완료"))
    return mid, memounits.uid(mid, "주제")


def test_redo_carries_materials(prompts):
    rid, (_src, u) = thought("생각"), _topic()
    mid = _press([rid, u], "a", one=True)
    _fail(mid)
    memos._write_meta(mid, dict(memos.load_meta(mid), told=1))
    assert memos.handle_rerun(mid)[2] == f"/memos/{mid}"                  # 고쳐 쓰는 길
    assert memos.load_meta(mid)["told"] == 0 and "exactly one" in prompts[1]
    meta = dict(memos.load_meta(mid), told=1)
    memos._write_meta(mid, meta)
    conn = tracker.connect()
    went.add([went.whole_row(mid, meta, tracker.create(conn, "이슈", size="S"))])
    conn.close()
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 글\n\n## 글\n글\n")
    memos._write_meta(mid, dict(meta, status="완료"))
    new = memos.handle_rerun(mid)[2].rsplit("/", 1)[1]                    # 새 메모의 길
    got = memos.load_meta(new)
    assert new != mid and (got["one"], got["recs"], got["units"], got["told"]) == (True, [rid], [u], 0)
    assert "exactly one" in prompts[2] and f"/thoughts?make={new}" in prompts[2]


def _source():
    """주제 둘인 다 된 메모 — (mid, uid 들)."""
    mid = memos.create_memo("원문", "t", "quick", extra={"thoughts": [], "at": 1})
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# t\n\n## 첫 주제\n글\n\n## 둘째 주제\n글\n")
    memos._write_meta(mid, dict(memos.load_meta(mid), status="완료"))
    return mid, [memounits.uid(mid, u.key) for u in went.of_memo(mid)]


def _put_off(mid, n):
    went.add([went.row(mid, memos.load_meta(mid), went.of_memo(mid)[n], "off")])


def _snapshot(mid):
    with open(os.path.join(went.thoughts.QUICK_DIR, "went.json"), encoding="utf-8") as f:
        return sorted(os.listdir(memos.MEMOS_DIR)), memos.load_meta(mid), f.read()


@pytest.mark.parametrize("gone", [False, True])
def test_redo_waits_for_the_bundle_of_its_topic(prompts, gone):
    """묶는 중에 앞 글을 다시 쓰면 주제 제목이 바뀌어, 묶음이 끝난 뒤 같은 생각이 둘로 선다."""
    src, (first, second) = _source()
    bundle = _press([first, thought("생각")], "a")
    if gone:
        _put_off(src, 1)
    before = _snapshot(src)
    code, html, loc = memos.handle_rerun(src)
    assert (code, loc) == (200, None) and "주제를 묶어 정리하는 중이다 — 끝난 뒤에 다시 누른다" in html
    assert _snapshot(src) == before and len(prompts) == 1
    memos._write_meta(bundle, dict(memos.load_meta(bundle), run={"label": "", "at": 1, "rc": 2}))      # 진 묶음은 안 막는다
    code, _html, loc = memos.handle_rerun(src)
    assert code == 302 and (loc == f"/memos/{src}") is not gone and len(prompts) == 2


def test_redo_after_an_unsettled_bundle_makes_a_new_memo(prompts):
    """묶음이 다 써졌는데 아직 「묶어 정리함」으로 안 적혔어도 앞 글을 고쳐 쓰지 않는다."""
    src, (first, _second) = _source()
    bundle = _press([first, thought("생각")], "a")
    memos._write_meta(bundle, dict(memos.load_meta(bundle), status="완료"))
    loc = memos.handle_rerun(src)[2]
    assert loc not in (None, f"/memos/{src}") and memos.load_meta(src)["status"] == "완료"


def test_redo_of_its_own_running_redo_goes_there_even_after_undo(prompts):
    """제 재정리를 기다리는 주제는 묶음이 아니다 — 그리로 보낸다. 되돌려 간 주제가 없어져도 앞 글은 안 고쳐 쓴다."""
    src, _uids = _source()
    _put_off(src, 1)
    new = memos.handle_rerun(src)[2]
    assert new != f"/memos/{src}" and memos.handle_rerun(src)[2] == new
    went.undo([_uids[1]])
    assert memos.handle_rerun(src)[2] == new and memos.load_meta(src)["status"] == "완료" and len(prompts) == 1


_TAKEN = "재료 가운데 이미 다른 데로 간 것이 있다 — 남은 것을 골라 다시 묶는다"


def _fail(mid):
    memos._write_meta(mid, dict(memos.load_meta(mid), run={"label": "", "at": 1, "rc": 2}))


def _refused(mid):
    """거절하고 아무것도 안 바꾼다."""
    before = _snapshot(mid)
    code, html, loc = memos.handle_rerun(mid)
    return (code, loc) == (200, None) and _TAKEN in html and _snapshot(mid) == before


@pytest.mark.parametrize("act", ["issue", "off"])
def test_failed_bundle_is_not_rerun_once_its_material_is_taken(prompts, act):
    src, (first, _second) = _source()
    bundle = _press([first, thought("생각")], "a")
    _fail(bundle)
    _put_off(src, 1)                                    # 재료가 아닌 주제
    assert memos.handle_rerun(bundle)[2] == f"/memos/{bundle}" and len(prompts) == 2
    _fail(bundle)
    more = {}
    if act == "issue":
        conn = tracker.connect()
        more = {"issue": tracker.create(conn, "이슈", size="S")}
        conn.close()
    went.add([went.row(src, memos.load_meta(src), went.of_memo(src)[0], act, **more)])
    assert _refused(bundle) and len(prompts) == 2
    if act == "off":
        went.undo([first])
        assert memos.handle_rerun(bundle)[2] == f"/memos/{bundle}"


def test_failed_bundle_waits_out_the_next_bundle_of_its_material(prompts):
    _src, (first, _second) = _source()
    bundle = _press([first, thought("생각")], "a")
    _fail(bundle)
    other = _press([first, thought("둘")], "b")
    assert _refused(bundle)
    _fail(other)
    assert memos.handle_rerun(bundle)[2] == f"/memos/{bundle}"
    _fail(bundle)
    memos._write_meta(other, dict(memos.load_meta(other), status="완료"))
    went.settle()                                       # 거절 앞의 장부 맞추기는 바꾼 것으로 안 센다
    assert _refused(bundle)                             # 다 되면 그 메모로 묶였다


def test_deleted_source_memo_does_not_stop_the_rerun(prompts):
    src, (first, _second) = _source()
    bundle = _press([first, thought("생각")], "a")
    _fail(bundle)
    _put_off(src, 0)
    assert _refused(bundle)
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, src))
    assert memos.handle_rerun(bundle)[2] == f"/memos/{bundle}"


def test_failed_redo_keeps_the_material_of_its_earlier_memo(prompts):
    src, (first, _second) = _source()
    bundle = _press([first, thought("생각")], "a")
    with open(os.path.join(memos.MEMOS_DIR, bundle, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# t\n\n## 묶은 것\n글\n\n## 남은 것\n글\n")
    memos._write_meta(bundle, dict(memos.load_meta(bundle), status="완료"))
    _put_off(bundle, 0)
    redo = memos.handle_rerun(bundle)[2].removeprefix("/memos/")     # 다 된 메모의 재정리는 재료가 갔어도 된다
    assert redo != bundle and memos.load_meta(redo)["units"] == [first]
    went.settle()
    _fail(redo)
    assert memos.handle_rerun(redo)[2] == f"/memos/{redo}" and len(prompts) == 3


def test_failed_rewrite_of_a_bundle_that_holds_material_runs_again(prompts):
    """다 됐던 묶음을 고쳐 쓰다 졌다 — 되돌려 이슈로 만든 재료가 하나 있어도, 이 메모로 묶인 나머지는 여기에만 서 있다."""
    src, (first, second) = _source()
    bundle = _press([first, second], "a")
    memos._write_meta(bundle, dict(memos.load_meta(bundle), status="완료"))
    went.settle()
    went.undo([first])
    conn = tracker.connect()
    went.add([went.row(src, memos.load_meta(src), went.of_memo(src)[0], "issue", issue=tracker.create(conn, "이슈", size="S"))])
    conn.close()
    assert memos.handle_rerun(bundle)[2] == f"/memos/{bundle}"
    _fail(bundle)
    assert memos.handle_rerun(bundle)[2] == f"/memos/{bundle}"
    _fail(bundle)
    went.undo([second])                                 # 묶인 재료가 하나도 없으면 다시 거절이다 — 남은 것은 제 자리에서 고른다
    assert _refused(bundle)


def _two_failed():
    """같은 주제 둘을 묶다 진 묶음 둘 — (주제 uid 들, 앞의 것, 뒤의 것)."""
    _src, uids = _source()
    early = _press(uids, "a")
    _fail(early)
    late = _press(uids, "b")
    _fail(late)
    return uids, early, late


def _locked(uids):
    """묶는 중이라 못 고르는 주제 수."""
    return len(tidy._taken([went.find(u) for u in uids]))


def test_rerun_of_the_earlier_failed_bundle_locks_its_material_again(prompts):
    """안 잠그면 도는 동안 같은 주제를 이슈로 만들거나 또 묶어 같은 생각이 둘로 선다."""
    uids, early, late = _two_failed()
    assert _locked(uids) == 0
    assert memos.handle_rerun(early)[2] == f"/memos/{early}" and len(prompts) == 3
    assert _locked(uids) == 2 and _refused(late)
    with pytest.raises(tidy.NoTidy) as e:
        _press(uids, "c")
    assert e.value.word == "gone" and len(prompts) == 3
    _fail(early)                                        # 또 지면 풀리고, 둘 다 다시 된다
    assert _locked(uids) == 0
    assert memos.handle_rerun(late)[2] == f"/memos/{late}" and len(prompts) == 4
    assert _locked(uids) == 2 and _refused(early)
    _fail(late)
    assert memos.handle_rerun(early)[2] == f"/memos/{early}" and _refused(late)
    memos._write_meta(early, dict(memos.load_meta(early), status="완료"))
    went.settle()
    assert [_view().of(*_at(u))["into"] for u in uids] == [early, early] and _refused(late)


def _at(u):
    mid, _meta, unit = went.find(u)
    return mid, unit


def test_a_rerun_joins_the_topic_whose_issue_was_deleted(prompts):
    """진 뒤에 이슈로 만들었다 지운 주제다. 새 메모에 들었는데도 앞에서 다시 고를 수 있으면 같은 생각이 둘로 선다."""
    import tracker
    _src, uids = _source()
    mid = _press(uids, "a")
    _fail(mid)
    src, unit = _at(uids[0])
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "잠깐 만든 것", size="S")
        went.add([went.row(src, memos.load_meta(src), unit, "issue", issue=iid)])
        assert _refused(mid)
        tracker.delete(conn, iid)
    finally:
        conn.close()
    assert memos.handle_rerun(mid)[2] == f"/memos/{mid}" and len(prompts) == 2
    memos._write_meta(mid, dict(memos.load_meta(mid), status="완료"))
    went.settle()
    assert [(_view().of(*_at(u)) or {}).get("into") for u in uids] == [mid, mid]


@pytest.mark.parametrize("how", ["rc", "raise"])
def test_a_rerun_that_does_not_launch_leaves_both_bundles_ready(prompts, monkeypatch, how):
    uids, early, late = _two_failed()
    good = memos.dispatch.run_claude

    def bad(*a, **kw):
        if how == "raise":
            raise RuntimeError("tmux down")
        return "", 1, "자리가 없다"
    monkeypatch.setattr(memos.dispatch, "run_claude", bad)
    assert memos.handle_rerun(early)[2] == f"/memos/{early}"
    assert tidy.memo_state(early)["state"] == "fail" and _locked(uids) == 0
    monkeypatch.setattr(memos.dispatch, "run_claude", good)
    assert memos.handle_rerun(late)[2] == f"/memos/{late}"
    _fail(late)
    assert memos.handle_rerun(early)[2] == f"/memos/{early}" and len(prompts) == 4


def test_a_rerun_that_cannot_lock_its_material_changes_nothing(prompts, monkeypatch):
    _uids, early, _late = _two_failed()
    before = _snapshot(early)

    def boom(mid):
        raise went.Broken("깨짐")
    monkeypatch.setattr(went, "rewait", boom)
    code, html, loc = memos.handle_rerun(early)
    assert (code, loc) == (200, None) and "기록을 읽지 못해 바꾸지 않았다" in html
    assert _snapshot(early) == before and len(prompts) == 2


def test_a_running_memo_is_not_launched_again(prompts):
    mid = _press([thought("생각"), thought("둘", "261226_150000")], "a", one=True)
    _fail(mid)
    assert memos.handle_rerun(mid)[2] == f"/memos/{mid}" and len(prompts) == 2
    before = memos.load_meta(mid)
    assert memos.handle_rerun(mid) == (302, "", f"/memos/{mid}")
    assert len(prompts) == 2 and memos.load_meta(mid) == before


@pytest.mark.parametrize("how", ["done", "failed", "died", "legacy"])
def test_a_memo_that_is_not_running_is_launched_again(prompts, monkeypatch, how):
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {"other"})
    mid = _press([thought("생각")], "a")
    long_ago = 1_700_000_000
    meta = memos.load_meta(mid)
    if how == "done":
        meta["status"] = "완료"                         # 이름은 아직 살아 있어도 된다
    elif how == "failed":
        meta["run"] = {"label": "", "at": long_ago, "rc": 2}
    elif how == "died":
        meta["run"] = {"label": "s", "at": long_ago, "rc": 0}
    else:                                               # 발사를 적기 전의 옛 메모
        meta = {k: v for k, v in meta.items() if k not in ("run", "at", "told", "recs", "units", "once")}
    memos._write_meta(mid, meta)
    os.utime(memos._meta_path(mid), (long_ago, long_ago))
    assert memos.handle_rerun(mid)[2] == f"/memos/{mid}" and len(prompts) == 2


def _both(first, second, monkeypatch):
    """`first` 의 상태를 적는 사이 `second` 를 누른다. 답 둘."""
    write, entered, release, got = memos._write_meta, threading.Event(), threading.Event(), {}

    def slow(mid, meta):
        if not entered.is_set():
            entered.set()
            release.wait(5)
        write(mid, meta)
    monkeypatch.setattr(memos, "_write_meta", slow)
    one, two = (threading.Thread(target=lambda n=n, m=m: got.update({n: memos.handle_rerun(m)})) for n, m in ((1, first), (2, second)))
    one.start()
    assert entered.wait(5)
    two.start()
    two.join(0.5)
    release.set()
    one.join(5)
    two.join(5)
    return got[1], got[2]


def test_two_presses_at_once_launch_one_session(prompts, monkeypatch):
    mid = _press([thought("생각")], "a")
    _fail(mid)
    one, two = _both(mid, mid, monkeypatch)
    assert one == two == (302, "", f"/memos/{mid}") and len(prompts) == 2


def test_two_bundles_of_one_material_rerun_at_once_launch_one_session(prompts, monkeypatch):
    _uids, early, late = _two_failed()
    one, two = _both(early, late, monkeypatch)
    assert one[2] == f"/memos/{early}" and two[2] is None and _TAKEN in two[1] and len(prompts) == 3


def test_the_second_press_does_not_wait_for_the_launch(monkeypatch):
    """잠금을 발사까지 쥐면 다른 메모의 「다시 하기」도 그동안 선다."""
    launched, entered, release = [], threading.Event(), threading.Event()
    monkeypatch.setattr(memos.dispatch, "run_claude", lambda *a, **kw: ("s", 0, ""))
    mid, other = _press([thought("생각")], "a"), _press([thought("둘", "261226_150000")], "b")
    _fail(mid)
    _fail(other)

    def slow(m):
        launched.append(m)
        if m == mid:
            entered.set()
            release.wait(5)
    monkeypatch.setattr(memos, "launch", slow)
    one = threading.Thread(target=memos.handle_rerun, args=(mid,))
    one.start()
    assert entered.wait(5)
    got = []
    two = threading.Thread(target=lambda: got.extend(memos.handle_rerun(m)[2] for m in (mid, other)))
    two.start()
    two.join(3)
    waited = two.is_alive()
    release.set()
    one.join(5)
    two.join(5)
    assert not waited and got == [f"/memos/{mid}", f"/memos/{other}"] and launched == [mid, other]


def test_quick_prompts_say_the_text_is_final_before_done():
    """세션이 완료를 적은 뒤 제목을 줄여 써서, 그 사이에 누른 「이슈로」가 「다시 써서 없다」로 거절됐다(이슈 #20856)."""
    for p in (memos.PROMPT_ONE, memos.PROMPT_MANY):
        assert p.index("First finish {d}/notes.md") < p.index('set "status" to "완료"')
        assert "Never touch notes.md again" in p


# ── 녹음마다 이슈 글 (이슈 #20897 판 2) ───────────────────────────────────


def test_each_prompt_counts_the_recordings_and_links_to_the_batch(prompts):
    mid = _press([thought("생각"), thought("또", "261226_150000")], "a", each=True, batch="20270101-000000-abcdef")
    p = " ".join(prompts[0].split())
    assert "EXACTLY 2 `## <제목>` sections" in p and "WITHIN one recording" in p and "{" not in prompts[0].replace("{wd_", "")
    assert '"이슈 글 2건이 됐다: <subject>"' in p and '/thoughts/make/20270101-000000-abcdef"' in p
    assert memos.read_text(mid, "raw.txt").startswith("## 1. 2026-12-26 14:32") and "\n\n## 2. 2026-12-26 15:00" in memos.read_text(mid, "raw.txt")


def test_one_text_of_a_batch_links_to_the_batch_and_its_material_has_no_number(prompts):
    mid = _press([thought("생각")], "a", one=True, batch="20270101-000000-abcdef")
    assert '"이슈 글이 됐다: <subject>"' in prompts[0] and '/thoughts/make/20270101-000000-abcdef"' in prompts[0]
    assert memos.read_text(mid, "raw.txt").startswith("## 2026-12-26 14:32")


def test_each_prompt_keeps_the_rules_of_one():
    def rule(p, head):
        at = p.index(head)
        return " ".join(p[at:p.index("\n   - ", at) if "\n   - " in p[at:] else len(p)].split())
    for head in ("   - Fix STT", "   - Drop NO request", "   - Remove fillers"):
        assert rule(memos.PROMPT_EACH, head)[:200] == rule(memos.PROMPT_ONE, head)[:200]
    assert memos.PROMPT_EACH.split("\n2. ")[1] == memos.PROMPT_ONE.split("\n2. ")[1]
