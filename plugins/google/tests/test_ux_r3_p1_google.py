"""관제소 UI/UX 감사 3회차(이슈 #760) — 구현자 p1 몫 중 비서·홈 화면 그물(판 G 가 `tests/test_ux_r3_p1.py`
에서 옮겼다). 테스트 이름이 감사 결과의 번호(G1-N)를 든다."""
import re

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import assist  # noqa: E402
import today  # noqa: E402
import tracker  # noqa: E402


# ── G1-2 /assist 메일 목록 행의 시각 ─────────────────────────────────────

def test_g1_2_mail_list_row_shows_console_time_but_form_keeps_raw():
    """2회차 C 는 메일 상세에만 `_mail_ts` 를 걸었다 — 목록 행은 RFC 2822 원문이었다."""
    raw = "Wed, 23 Sep 2026 18:15:40 +0900"
    rows = [{"uid": "7", "msgid": "<m@x>", "unread": False, "subject": "제목",
             "frm": "보낸이", "when": raw}]
    html = assist._mail_rows(rows, {}, "TOK")
    i = html.index('<div class="rp-tail">')                     # 행 꼬리 줄(이슈 #2308 공용 행 → 판 부품)
    detail = html[i:html.index("</div>", i)]
    assert 'class="ts"' in detail
    assert "+0900" not in detail and "Wed," not in detail
    # 등록 폼의 숨은 값은 원문 그대로 — 이슈로 넘어가는 값이지 화면 표기가 아니다
    assert f'name="when" value="{raw}"' in html


# ── G1-3 /assist 일정 추가 폼(#2348 판단 62 로 「다가오는 일정」 끝 줄의 판 안) ─────────────

def test_g1_3_event_form_gives_the_date_its_own_row_on_phones():
    assert '<div class="formrow evwhen">' in assist._event_form("TOK")
    html = assist.render_assist_page("TOK")                    # 규칙은 화면이 싣는다 — 판·시트로 복제된 폼도 먹는다
    css = html[html.index("<style>@media (max-width:700px){.formrow.evwhen"):]
    css = css[:css.index("</style>")]
    phone = css[css.index("@media (max-width:700px)"):]
    assert ".formrow.evwhen{flex-wrap:wrap}" in phone
    assert ".formrow.evwhen>input[type=date]{flex-basis:100%}" in phone
    # 규칙은 이 폼에만 — 이슈 편집 폼의 `.formrow` 까지 접으면 안 된다
    assert re.search(r"(?<![\w.-])\.formrow\{", css) is None


def test_g1_3_allday_checkbox_uses_the_checkbox_line_idiom():
    html = assist._event_form("TOK")
    assert re.search(r'<label class="cbline[^"]*"><input type="checkbox" '
                     r'name="allday"', html)
    assert '<label class="meta"><input type="checkbox" name="allday"' not in html


# ── G1-27 홈 일별 처리 ─────────────────────────────────────────────────

def test_g1_27_bars_card_is_not_drawn_on_an_empty_week():
    conn = tracker.connect()
    try:
        assert today.closed_bars_card(conn) == ""
    finally:
        conn.close()
