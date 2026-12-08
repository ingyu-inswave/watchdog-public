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


def test_g6_9_share_row_and_raw_card_use_fold_idioms():
    mid = _done_meeting()
    html = share.render_card(mid, meetings.load_meta(mid), ["김"], "T")
    assert html.startswith('<details class="fold-inline mt-tool" id="share"><summary>')      # 손질 카드 안의 한 줄이다(이슈 #2310)
    assert "<details><summary" not in html
    code, page = meetings.render_detail_page(mid, "T")
    assert code == 200
    assert '<details class="card mt-raw"><summary>원문 보기' in page
    assert '<div class="card"><details><summary>원문 보기' not in page


# ── G6-25 최근 발송 시각 ─────────────────────────────────────────────────────

def test_g6_25_last_share_time_goes_through_ui_ts():
    meta = {"title": "t", "created": "2026-09-22 10:00",
            "shared": [{"at": "2026-09-22 17:51", "to": ["a@b"]}]}
    html = share.render_card("m1", meta, [], "T")
    assert '<span class="ts" title="2026-09-22 17:51:00">' in html
    assert "최근 발송 2026-09-22 17:51" not in html


# ── G6-26 회의록 목록의 두 「확인」 ──────────────────────────────────────────

def test_g6_26_review_toggle_explains_what_a_press_does():
    mid = _done_meeting()
    btn = r'<button type="submit" class="btn sm ghost">(.*?)</button>'
    # 글이 곧 설명이다 — 상태가 아니라 누르면 되는 것을 말한다(이슈 #2310)
    assert re.findall(btn, meetings.render_list_page("T")) == ["확인함으로"]
    meetings.handle_reviewed(mid, {"next": ["list"]})
    assert re.findall(btn, meetings.render_list_page("T")) == ["확인 해제"]


def test_g6_26_issue_derived_state_says_why_it_cannot_be_cleared(monkeypatch):
    mid = _done_meeting()
    monkeypatch.setattr(meetings, "_extracted_mids", lambda: {mid})
    html = meetings.render_list_page("T")
    m = re.search(r'<span class="mt-done" title="([^"]*)">이슈로 확인</span>', html)
    assert m and "못 푼다" in m.group(1)
    assert f'action="/meetings/{mid}/reviewed"' not in html


# ── G6-27 회의록 상세 제목 = 주제 ───────────────────────────────────────────

def test_g6_27_detail_title_is_the_subject_and_slug_moves_to_meta():
    subject = "베타은행 PoC 웹에이전트 연동 협의"
    mid = _done_meeting(subject=subject)
    _code, page = meetings.render_detail_page(mid, "T")
    # 주제는 여러 줄 제목 — 종전 부제 자리처럼 전문이 보인다.
    assert f'<h2 class="mt-t">{subject}</h2>' in page
    assert not re.search(r"\.mt-t\{[^}]*(?:nowrap|ellipsis|line-clamp)", meetings.CSS)
    meta_line = re.search(r'<p class="mt-tail">((?:(?!</p>).)*?20260922_162121_베타은행poc시연'
                          r'(?:(?!</p>).)*)</p>', page)
    assert meta_line and 'class="ts"' in meta_line.group(1)
    assert page.count(subject) == 1            # 부제로 한 번 더 쓰지 않는다


def test_g6_27_without_subject_the_slug_stays_the_title():
    mid = _done_meeting()
    _code, page = meetings.render_detail_page(mid, "T")
    assert '<h2 class="mt-t">20260922_162121_베타은행poc시연</h2>' in page
    assert page.count("20260922_162121_베타은행poc시연") == 1



# ── G5-9 handoff · F1-e 회의록 인코딩 select 셰브런 ─────────────────────────

def test_meetings_enc_select_leaves_look_to_shared_rule():
    # 인라인 `background:` shorthand 는 공통 규칙의 셰브런(background-image)을 지운다.
    html = meetings.render_list_page("T", upload=True)
    tag = re.search(r'<select id="enc"[^>]*>', html).group(0)
    style = re.search(r'style="([^"]*)"', tag)
    assert not style or "background" not in style.group(1), tag


# ── 확인 단추의 키보드 초점(옛 툴팁 알약 자리) ──────────────────────────────

def test_meeting_list_review_button_takes_focus_while_unseen():
    """마우스 화면에서 안 보이는 동안에도 Tab 이 닿는다 — 숨기는 길이 `opacity` 하나다. 폰(밀기)에서만 걷는다."""
    css = re.sub(r"/\*.*?\*/", "", meetings.CSS, flags=re.S)
    unseen = re.search(r"\.mt-row:not\(:hover,:focus-within\)>\.mt-ok\{([^}]*)\}", css).group(1)
    assert "opacity:0" in unseen and "display" not in unseen and "visibility" not in unseen
    gone = re.findall(r"@media ([^{]*)\{[^@]*?\.mt-ok\{display:none\}", css)
    assert gone == ["(max-width:1179px) and (pointer:coarse)"]


# ── 거르기 칸(이슈 #20007 판 4) ─────────────────────────────────────────────

def _row_tag(html, mid):
    """그 회의 행(`.mt-row`)의 여는 태그."""
    i = html.index(f'/meetings/{mid}"')
    j = html.rindex('class="rp-2 mt-row"', 0, i)
    return html[j:html.index(">", j)]


def test_list_filter_box_stands_above_the_list_it_filters():
    mid = _done_meeting(subject='주간 "회의"')
    html = meetings.render_list_page("T", ' "주간" ')
    inp = re.search(r"<input [^>]*data-wd-filter[^>]*>", html).group(0)
    assert 'value="&quot;주간&quot;"' in inp and 'placeholder="회의 제목·날짜 거르기"' in inp and 'data-unit="회의록"' in inp
    marks = ['<div class="wf-bar mt-bar">', inp, '<div class="mt-rows" data-wd-meets>',
             f'/meetings/{mid}"', 'data-wd-fzero data-subj="회의록이" hidden>',
             f'<script>{meetings.ui.FILTERBOX_JS}</script><script>{meetings.ui.LISTFIND_JS}</script>']
    at = [html.index(m) for m in marks]
    assert at == sorted(at), at
    # 걸린 글을 칠하는 자리 — 제목, 그리고 번호와 시각
    assert '<div class="rp-t" data-wd-name>주간 &quot;회의&quot;</div>' in html
    assert re.search(r'<span data-wd-name>M\d+ · <span class="ts"', html)
    assert ".mt-row[hidden]{display:none}" in meetings.CSS       # 행이 flex 라 [hidden] 기본 규칙을 이긴다


def test_list_rows_carry_name_file_title_number_and_typed_dates(monkeypatch):
    mid = _done_meeting(subject="분기 점검")
    meta = meetings.load_meta(mid)
    meta.update(created="2026-12-03 10:00", no=98)
    meetings._write_meta(mid, meta)
    monkeypatch.setattr(meetings, "_who", lambda m: "홍길동")
    want = 'data-ids="98" data-title="분기 점검 20260922_162121_베타은행poc시연 M98 2026-12-03 12월 3일 12/3 12-3"'
    html = meetings.render_list_page("T")
    assert "홍길동" in html                                      # 참석자는 보이되 거르는 글에는 없다(설계 2.2)
    assert want in _row_tag(html, mid)                          # 확인 폼이 있는 행
    monkeypatch.setattr(meetings, "_extracted_mids", lambda: {mid})
    assert want in _row_tag(meetings.render_list_page("T"), mid)    # 폼이 없는 행(이슈로 확인)


def test_list_row_attrs_without_subject_number_or_readable_date():
    assert meetings._find_attrs({"title": "파일", "created": "언젠가"}, "파일") == ' data-title="파일 언젠가"'
    assert (meetings._find_attrs({"title": "<b>", "created": None, "no": 7}, "이름")
            == ' data-ids="7" data-title="이름 &lt;b&gt; M7"')


def test_list_without_meetings_has_no_filter_box(monkeypatch):
    monkeypatch.setattr(meetings, "list_meetings", lambda: [])
    html = meetings.render_list_page("T", "글")
    assert "data-wd-fbox" not in html and meetings.ui.LISTFIND_JS not in html
    assert 'action="/meetings/upload"' in html                  # 다음 행동은 업로드뿐이다
