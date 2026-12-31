"""회의록·메모 화면의 UX 그물 — 핵심 테스트에서 옮겨 왔다(판 E, #1017).

UX 감사 3회차(이슈 #760)의 G1-19(`test_ux_r3_p1`), G6-9·G6-25·G6-26·G6-27·G5-9(`test_ux_r3_p2`),
툴팁 알약의 키보드 초점(`test_kbd_repairs`) 가운데 회의록·메모 화면 자체를 재는 것들이다. 테스트
이름은 감사 결과 번호를 그대로 든다 — 되돌림이 빨갛게 설 때 어느 결함이 되살아났는지 읽힌다."""
import os
import re
import sys
import time

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))   # 핵심 — 플러그인→핵심 import 는 허용

import pytest  # noqa: E402

import config  # noqa: E402
import join  # noqa: E402
import join_page  # noqa: E402
import meetings  # noqa: E402
import memos  # noqa: E402
import picks  # noqa: E402
import recdoor  # noqa: E402
import share  # noqa: E402
import tracker  # noqa: E402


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
    assert 'value="&quot;주간&quot;"' in inp and 'placeholder="회의 제목·날짜 필터"' in inp and 'data-unit="회의록"' in inp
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


# ── 나뉜 녹음 합치기(이슈 #20811) — 화면 한 장으로 재는 것 ──────────────────────

def _seed_part(name, at, minutes, subject):
    """정리가 끝난 나뉜 회의록 — 고를 할 일이 하나 있다. 날짜는 어제다(권하기는 올린 지 이레까지)."""
    day = time.strftime("%Y%m%d", time.localtime(time.time() - 86400))
    mid = meetings.create_meeting(f"00:00\n{name} 첫 말\n\n{minutes}:00\n{name} 끝 말\n", name, "audio", orig_name=f"{name}_{day[2:]}_{at}00.m4a",
                                  base=f"{day}-15{at}")
    meetings._write_meta(mid, {**meetings.load_meta(mid), "status": "완료", "subject": subject})
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(f"# 회의\n\n요약 첫 줄이다.\n\n## 액션 아이템\n\n- [ ] ({config.ME_NAME}) {name} 뒤에 할 일 [⏱ 00:00]\n")
    return mid


@pytest.fixture
def parts(monkeypatch):
    monkeypatch.setattr(config, "ME_NAME", "한도윤")
    monkeypatch.setattr(meetings, "launch", lambda mid: None)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    return [_seed_part("팀회의1", "1302", 47, "출고 화면 <개편> \"범위\""), _seed_part("팀회의2", "1356", 35, "출고 화면 개편 일정")]


@pytest.fixture
def joined(parts):
    mid = join.make(parts)
    meetings._write_meta(mid, {**meetings.load_meta(mid), "status": "완료", "subject": "출고 화면 개편"})
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 회의\n\n합친 요약이다.\n\n## 액션 아이템\n\n- [ ] (한도윤) 모아서 할 일 [⏱ 47:00]\n")
    return mid


def _screen(mid):
    code, page = meetings.render_detail_page(mid, "TOK")
    assert code == 200
    return re.sub(r"<(style|script)\b(?![^>]*application/json).*?</\1>", "", page, flags=re.S)


def test_absorbed_meeting_is_for_reading_only(parts, joined):
    assert "data-mp" in _screen(joined) and 'id="tools"' in _screen(joined)
    page = _screen(parts[0])
    assert "data-mp" not in page and 'id="tools"' not in page and "/reviewed" not in page and "/rerun" not in page
    assert "합쳐졌다" in page and "요약 첫 줄이다." in page and "원문 보기" in page
    assert "할 일 고르기와 손질은 합친 회의록에서 한다. 이것만 지우려면 거기서 먼저 합치기를 되돌린다." in page


def test_absorbed_meeting_without_its_own_summary_says_so(parts, joined):
    os.remove(os.path.join(meetings.MEETINGS_DIR, parts[0], "notes.md"))
    assert "이 녹음만의 요약은 없다. 요약과 할 일은 합친 회의록에 있다." in _screen(parts[0])


def test_undone_meeting_keeps_only_its_own_delete(parts, joined):
    join.undo(joined)
    page = _screen(joined)
    assert "data-mp" not in page and "합치기를 되돌렸다" in page and "합친 요약이다." in page
    tools = page[page.index('id="tools"'):]
    tools = tools[:tools.index("</details>")]
    assert re.findall(r'action="([^"]*)"', tools) == [f"/meetings/{joined}/delete"] and "이 합친 회의록만 삭제" in tools
    assert "이 합친 회의록만 지운다. 나뉜 회의록 2건은 그대로다. 지우면 되돌릴 수 없다" in tools
    assert "data-mp" in _screen(parts[0]) and 'id="tools"' in _screen(parts[0])          # 나뉜 것은 도로 보통 회의록이다


def test_undone_meeting_shows_what_was_picked_after_joining(joined):
    conn = tracker.connect()
    try:
        row = picks.board(joined, conn)["items"][0]
        picks.apply(joined, conn, [{"key": row["k"], "act": "issue", "rev": row["rev"], "group": ""}])
        conn.commit()
    finally:
        conn.close()
    join.undo(joined)
    page = _screen(joined)
    assert re.search(r'합친 뒤에 고른 할 일 <span class="jn-m">1</span>', page) and re.search(r'<a href="/issues/\d+"[^>]*>.*?모아서 할 일.*?이슈로 · #\d+', page, re.S)
    assert "이슈는 그대로다. 나뉜 회의록에서는 이 할 일이 아직 안 고른 것으로 보인다." in page


def test_deleting_a_joined_meeting_says_the_parts_go_too(joined):
    assert "녹음 2개의 회의록도 함께 지운다. 나누려면 취소하고 머리의 「합치기 되돌리기」를 쓴다. 지우면 되돌릴 수 없다" in _screen(joined)


@pytest.mark.parametrize("speakers", [False, True])
def test_raw_text_shows_where_the_second_recording_starts(joined, monkeypatch, speakers):
    if speakers:
        monkeypatch.setattr(meetings, "attributed_blocks", lambda mid: ([(0, "한도윤", "첫 말"), (2820, "", "끝 말"), (2820, "", "둘째 첫 말")], True))
    page = _screen(joined)
    raw = page[page.index("원문 보기"):]
    first, second = raw.split('id="part2"')
    assert '<div class="q" id="part1">' in first and "둘째 녹음" in second and "13:56 시작 · 앞 녹음이 끝나고 7분 뒤" in second
    assert 'id="t0"' in first and 'id="t2820"' in second and 'id="part3"' not in raw
    assert speakers or "\n\n<div" not in raw                 # 경계 위에 빈 줄이 남으면 위아래 여백이 어긋난다
    assert "둘째 녹음" not in meetings.read_text(joined, "raw.txt") and "13:56" not in meetings.read_text(joined, "raw.txt")


@pytest.mark.parametrize("speakers", [False, True])
def test_the_last_line_of_the_first_recording_stays_above_the_border(joined, monkeypatch, speakers):
    """앞 녹음의 마지막 시각 줄과 뒤 녹음의 첫 줄이 같은 초(47:00)여도 앞의 것은 경계 위에 선다."""
    if speakers:
        text = meetings._raw_blocks(meetings.read_text(joined, "raw.txt"))
        monkeypatch.setattr(meetings, "attributed_blocks", lambda mid: ([(t, "한도윤", w) for t, w in text], True))
    page = _screen(joined)
    first, second = page[page.index("원문 보기"):].split('id="part2"')
    assert first.count("47:00") == 1 and second.count("47:00") == 1


def test_titles_stand_as_letters(parts, joined):
    whole = "출고 화면 &lt;개편&gt; &quot;범위&quot;"
    for page in (_screen(joined), join_page.confirm(parts, [], "TOK")[1], _screen(parts[0]), meetings.render_list_page("TOK")):
        assert "<개편>" not in page
    assert whole in _screen(joined) and whole in _screen(parts[0])
    join.undo(joined)
    assert whole in join_page.confirm(parts, [], "TOK")[1] and "<개편>" not in join_page.confirm(parts, [], "TOK")[1]


def test_broken_join_record_reads_as_an_ordinary_meeting(joined):
    with open(os.path.join(meetings.MEETINGS_DIR, joined, "join.json"), "w", encoding="utf-8") as f:
        f.write("{깨짐")
    page = _screen(joined)
    assert page.count("합친 기록을 읽지 못했다") == 1 and "data-mp" in page and 'id="tools"' in page and "합친 요약이다." in page
    assert "합치기 되돌리기" not in page and 'id="part2"' not in page


@pytest.mark.parametrize("where", ["offers", "records", "all_recs"])
def test_list_and_detail_stand_when_joining_cannot_be_read(parts, monkeypatch, capsys, where):
    def boom(*a, **k):
        raise ValueError("못 읽는다")
    monkeypatch.setattr({"offers": join, "records": join_page.joinfile, "all_recs": join_page.apprec}[where], where, boom)
    if where == "all_recs":
        monkeypatch.setattr(recdoor, "card", lambda *a: "")        # 카드는 제 오류를 제가 말한다
    page = meetings.render_list_page("TOK")
    assert "출고 화면 개편 일정" in page and "이어진 녹음 같다" not in page
    page = _screen(parts[1])
    assert "요약 첫 줄이다." in page and 'class="jn"' not in page
    assert "못 읽는다" in capsys.readouterr().err


def test_every_screen_with_a_join_form_carries_its_script(parts):
    """폰 껍데기에서 드러난 목록이 다시 받는 것과 `#join` 착지가 이 스크립트에 있다. 이음 줄이 없는 회의록에는 안 싣는다."""
    lone = _seed_part("외딴 회의", "2000", 10, "외딴 회의")
    has = lambda page: join_page.JS in page  # noqa: E731
    assert has(meetings.render_list_page("TOK")) and has(meetings.render_detail_page(parts[0], "TOK")[1]) and has(join_page.confirm(parts, [], "TOK")[1])
    assert not has(meetings.render_detail_page(lone, "TOK")[1])
    mid = join.make(parts)
    assert has(meetings.render_detail_page(mid, "TOK")[1])
    join.undo(mid)
    assert has(meetings.render_detail_page(mid, "TOK")[1])
