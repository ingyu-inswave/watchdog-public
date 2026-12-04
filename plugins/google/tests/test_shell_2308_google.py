"""관제소 셸 판 1(이슈 #2308 판단 1·2) — google 화면(비서·오늘·달력)의 머리 부제를 걷고 신선도는 절 머리 꼬리로."""
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import assist  # noqa: E402
import calendar_page  # noqa: E402
import today  # noqa: E402
import tracker  # noqa: E402


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


def test_group_a_google_screens_carry_no_header_subtitle():
    assert '<p class="sub">' not in assist.render_assist_page("tok")
    assert '<p class="sub">' not in today.render_today_page("tok")
    assert '<p class="sub">' not in calendar_page.render_page(view_raw="week", today="2026-08-24")


def test_calendar_drag_hint_still_said_in_the_body():
    """머리 부제 「칸이 곧 날짜 — 끌어서 옮긴다」를 뺀 근거 — 머리 카드 범례가 같은 안내를 이미 한다."""
    html = calendar_page.render_page(view_raw="week", today="2026-08-24")
    assert "블록을 다른 날 칸으로 끌면 <b>그 날짜로</b> 저장" in html


def test_assist_cards_put_collected_time_in_the_head():
    """절마다 제 수집 시각을 머리 오른쪽 꼬리에 단다 — 밑줄에는 새로고침만 남는다."""
    card = assist.frag_card("일정", 3, "<p>x</p>", 180, "/assist", tail=True)
    head, foot = card.split("</div>", 1)
    assert '<span class="ctail" title="3분 전 수집">3분 전 수집</span>' in head
    assert foot.endswith('<p class="meta"><a href="/assist?fresh=1">새로고침</a></p></div>')
    assert "수집" not in foot


def test_assist_swr_mark_stays_on_the_underline_row():
    """SWR 진행 표시(`.busy`)는 꼬리가 아니라 밑줄에 선다(리뷰 Minor 2) — 폰 꼬리 폭(`calc(45% - 56px)`)에서는 「 · 갱신 중…」과
    폴링 상한의 「 · 갱신 지연 — 새로고침으로 확인」이 말줄임으로 잘렸다. 밑줄은 감싸므로 다 읽힌다. FRAG_JS 는 `.busy` 를 카드 안
    어디서든 찾아 바꿔 쓰므로 자리를 옮겨도 실토는 그대로 일어난다."""
    busy = assist.frag_card("일정", 3, "<p>x</p>", 0, "/assist", refetch="/fragment/assist-cal", tail=True)
    head, foot = busy.split("</div>", 1)
    assert '<span class="ctail" title="방금 수집">방금 수집</span>' in head and "busy" not in head
    assert foot.endswith('<p class="meta"><a href="/assist?fresh=1">새로고침</a>'
                         '<span class="busy"> · 갱신 중…</span></p></div>')


def test_frag_card_default_keeps_the_old_footer():
    """무리 밖 화면(로드맵 달력 카드)은 종전 밑줄 그대로다."""
    card = assist.frag_card("일정", 3, "<p>x</p>", 180, "/roadmap")
    assert 'class="ctail"' not in card
    assert '<p class="meta">3분 전 수집 · <a href="/roadmap?fresh=1">새로고침</a></p>' in card


def test_today_freshness_note_sits_on_the_first_list_after_quick_add():
    card = today.waiting_card(agents=None, asked=True)
    assert "나를 기다리는 것" in card
    assert f'<span class="ctail" title="{today.FRESH_NOTE}">{today.FRESH_NOTE}</span>' in card
    assert today.FRESH_NOTE == "신호는 즉시 · 세션·일정은 캐시"
