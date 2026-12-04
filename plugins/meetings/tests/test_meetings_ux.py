"""회의록·메모 화면의 UX 그물 — 핵심 테스트에서 옮겨 왔다(판 E, #1017).

UX 감사 3회차(이슈 #760)의 G1-19(`test_ux_r3_p1`), G6-9·G6-25·G6-26·G6-27·G5-9(`test_ux_r3_p2`),
툴팁 알약의 키보드 초점(`test_kbd_repairs`) 가운데 회의록·메모 화면 자체를 재는 것들이다. 테스트
이름은 감사 결과 번호를 그대로 든다 — 되돌림이 빨갛게 설 때 어느 결함이 되살아났는지 읽힌다."""
import os
import re
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))   # 핵심 — 플러그인→핵심 import 는 허용

import meetings  # noqa: E402
import memos  # noqa: E402
import share  # noqa: E402


# ── G1-19 메모 상세의 그룹·되돌아가기 ────────────────────────────────────

def test_g1_19_voice_memo_detail_lights_records_and_links_back():
    mid = memos.create_memo("본문", "출근길", "audio")
    code, html = memos.render_detail_page(mid, "tok")
    assert code == 200
    assert '<a href="/meetings" class="on">' in html
    assert '<a href="/meetings">← 기록</a>' in html


def test_g1_19_text_memo_detail_lights_inbox_and_links_back():
    mid = memos.create_memo("본문", "t", "paste")
    _code, html = memos.render_detail_page(mid, "tok")
    assert '<a href="/inbox" class="on">' in html
    assert '<a href="/inbox">← 인박스</a>' in html


# ── G6-9 맨 summary → 관용구 ────────────────────────────────────────────────

def _done_meeting(subject=""):
    mid = meetings.create_meeting("00:00\n본문", "20260922_162121_베타은행poc시연", "paste")
    meta = meetings.load_meta(mid)
    meta["status"] = "완료"
    if subject:
        meta["subject"] = subject
    meetings._write_meta(mid, meta)
    return mid


def test_g6_9_speaker_correction_uses_fold_inline(monkeypatch):
    mid = _done_meeting()
    monkeypatch.setattr(meetings, "load_speakers", lambda m: {
        "status": "ok", "clusters": [{"cid": 0, "name": "한지훈 프로",
                                      "minutes": 3, "score": 0.9}]})
    html = meetings._speakers_card(mid, "T")
    assert re.search(r'<details class="fold-inline"[^>]*><summary>'
                     r'<span class="msr" aria-hidden="true">edit</span> 정정</summary>', html), html
    assert 'summary class="meta"' not in html


def test_g6_9_share_and_raw_cards_use_details_card():
    mid = _done_meeting()
    html = share.render_card(mid, meetings.load_meta(mid), ["김"], "T")
    assert html.startswith('<details class="card"><summary>')
    assert "<details><summary" not in html
    code, page = meetings.render_detail_page(mid, "T")
    assert code == 200
    assert '<details class="card"><summary>원문 보기' in page
    assert '<div class="card"><details><summary>원문 보기' not in page


# ── G6-25 최근 발송 시각 ─────────────────────────────────────────────────────

def test_g6_25_last_share_time_goes_through_ui_ts():
    meta = {"title": "t", "created": "2026-09-22 10:00",
            "shared": [{"at": "2026-09-22 17:51", "to": ["a@b"]}]}
    html = share.render_card("m1", meta, [], "T")
    assert '<span class="ts" title="2026-09-22 17:51:00">' in html
    assert "최근 발송 2026-09-22 17:51" not in html


# ── G6-26 회의록 목록의 두 「확인」 ──────────────────────────────────────────

def test_g6_26_review_toggle_explains_what_a_press_does(monkeypatch):
    mid = _done_meeting()
    html = meetings.render_list_page("T")
    btn = re.search(r'<button type="submit" class="pill warn"([^>]*)>', html)
    assert btn and "data-tip=" in btn.group(1)
    meetings.handle_reviewed(mid, {"next": ["list"]})
    html = meetings.render_list_page("T")
    btn = re.search(r'<button type="submit" class="pill ok"([^>]*)>', html)
    assert btn and "확인 취소" in btn.group(1)


def test_g6_26_issue_derived_pill_says_why_it_is_not_a_button(monkeypatch):
    mid = _done_meeting()
    monkeypatch.setattr(meetings, "_extracted_mids", lambda: {mid})
    html = meetings.render_list_page("T")
    m = re.search(r'<span class="pill ok"([^>]*)>(.*?)</span>\s*</a>', html, re.S)
    assert m, html
    assert "이슈로 확인" in m.group(2)
    assert "data-tip=" in m.group(1)
    assert f'action="/meetings/{mid}/reviewed"' not in html


# ── G6-27 회의록 상세 제목 = 주제 ───────────────────────────────────────────

def test_g6_27_detail_title_is_the_subject_and_slug_moves_to_meta():
    subject = "베타은행 PoC 웹에이전트 연동 협의"
    mid = _done_meeting(subject=subject)
    _code, page = meetings.render_detail_page(mid, "T")
    # 주제는 여러 줄 제목(`.card-title.wrap`) — 종전 부제 자리처럼 전문이 보인다.
    assert f'<span class="card-title wrap">{subject}</span>' in page
    meta_line = re.search(r'<p class="meta">((?:(?!</p>).)*?20260922_162121_베타은행poc시연'
                          r'(?:(?!</p>).)*)</p>', page)
    assert meta_line and 'class="ts"' in meta_line.group(1)
    assert page.count(subject) == 1            # 부제로 한 번 더 쓰지 않는다


def test_g6_27_without_subject_the_slug_stays_the_title():
    mid = _done_meeting()
    _code, page = meetings.render_detail_page(mid, "T")
    assert '<span class="card-title wrap">20260922_162121_베타은행poc시연</span>' in page
    assert page.count("20260922_162121_베타은행poc시연") == 1



# ── G5-9 handoff · F1-e 회의록 인코딩 select 셰브런 ─────────────────────────

def test_meetings_enc_select_leaves_look_to_shared_rule():
    # 인라인 `background:` shorthand 는 공통 규칙의 셰브런(background-image)을 지운다.
    html = meetings.render_list_page("T")
    tag = re.search(r'<select id="enc"[^>]*>', html).group(0)
    style = re.search(r'style="([^"]*)"', tag)
    assert not style or "background" not in style.group(1), tag


# ── 툴팁 알약의 키보드 초점(`test_kbd_repairs::test_three_tip_spans_take_focus` 의 셋째) ──

def test_meeting_list_review_pill_takes_focus():
    with open(meetings.__file__, encoding="utf-8") as f:
        assert '<span class="pill ok" tabindex="0"' in f.read()
