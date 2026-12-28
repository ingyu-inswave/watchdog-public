"""memos 저장 계층 — 왕복·id 검증·업로드·렌더·내비.

spec: specs/2026-08-14-voice-memo-track-design.md. meetings 실측 함정을 계승:
id 검증은 regex 직접 단언(load_meta 경유는 디렉터리 부재 OSError 로도 None 이
나와 가짜 그물이 된다 — meetings 재리뷰 변이 실측)."""
import os
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))   # 핵심 — 플러그인→핵심 import 는 허용

import config
import console
import memos
import ui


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
    def fake_run(prompt, seq, cwd="~", model=None, once=False, effort=None, sid="", picked=None, allow=None):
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


def _memo_with_actions(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("원문", "회고 메모", "audio")
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w",
              encoding="utf-8") as f:
        f.write(_ACTION_NOTES)
    return mid


def test_to_issues_each_and_taken_guard(monkeypatch, tmp_path):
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
    # 카드: 담긴 항목은 이슈 링크, 남은 항목은 체크박스
    html = memos.render_detail_page(mid, "tok")[1]
    assert f'href="/issues/{iid}"' in html
    assert 'name="pick" value="1"' in html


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


def test_no_action_card_without_actions(monkeypatch, tmp_path):
    _use_tmp(monkeypatch, tmp_path)
    mid = memos.create_memo("원문", "t", "audio")
    with open(os.path.join(str(tmp_path), mid, "notes.md"), "w",
              encoding="utf-8") as f:
        f.write("# 제목\n액션 없는 메모")
    html = memos.render_detail_page(mid, "tok")[1]
    assert "액션 아이템 → 이슈" not in html


def test_action_card_isolated_on_db_failure(monkeypatch, tmp_path):
    """DB 예외가 카드 안에서 끝나야 한다 — 새면 메모 본문까지 통째로 500
    (meetings 리뷰 I2 계승)."""
    mid = _memo_with_actions(monkeypatch, tmp_path)
    def boom(path=None):
        raise sqlite3.OperationalError("disk full")
    import sqlite3
    monkeypatch.setattr(memos.tracker, "connect", boom)
    code, html = memos.render_detail_page(mid, "tok")
    assert code == 200
    assert "액션 아이템 카드를 그리지 못했다" in html
    assert "본문 한 줄" in html                     # 본문은 살아 있다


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


def test_memo_prompt_uses_notify_piece(monkeypatch, tmp_path):
    """메모 정리 세션의 알림 줄도 조각에서 온다(결정 947.31). `<subject>` 는 세션이 채운다."""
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
    assert f"SAY[{url}] 메모 정리: <subject>" in calls[1]
    assert "bin/notify" not in calls[1]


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
