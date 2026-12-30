import os, re, sys
import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import pytest
import assist
import customer
import customer_doors
import tracker


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    """라이브 ~/.watchdog/tracker.db 를 절대 건드리지 않는다."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


GCAL_RAW = """일정 (2026-08-08 ~ 2026-08-11) — 3건

── 2026-08-10 (월) ──
  [2026-08-10 10:00 ~ 11:00] [엣지스퀘어] 업무 회의
    장소: 본사-20-M회의실(Matrix) (6)
    참석: 본사-20-M회의실(Matrix) (6), 정민호

  [2026-08-10 14:00 ~ 15:00] [감마은행 PoC] 회의
    장소: 본사-20-M회의실(Matrix) (6)
"""

GMAIL_RAW = """[UID:11982] Fri, 07 Aug 2026 16:09:29 -0700 (PDT)
  From: user@example.com
  Subject: [dev-watch] 2026-08-08 도구 변경 점검

[UID:11980] Fri, 7 Aug 2026 15:06:48 +0900
  From: 홍길동 <hong@example.com>
  Subject: Fwd: [공지] 8월 정기배포 <script>x</script>
"""

NEW_RAW = """[UID:42] Tue, 12 Aug 2026 10:00:00 +0900
  From: 김책임 <kim@example.com>
  Subject: 자료 요청
  Message-ID: <abc@example.com>
  Unread: yes

"""


def test_parse_calendar():
    rows = assist.parse_calendar(GCAL_RAW)
    assert len(rows) == 2
    assert rows[0]["when"] == "2026-08-10 10:00 ~ 11:00"
    assert rows[0]["title"] == "[엣지스퀘어] 업무 회의"
    assert rows[0]["place"] == "본사-20-M회의실(Matrix) (6)"
    assert rows[1]["title"] == "[감마은행 PoC] 회의"
    assert assist.parse_calendar("") == []
    assert assist.parse_calendar("일정 (…) — 0건\n") == []


def test_parse_mail():
    rows = assist.parse_mail(GMAIL_RAW)
    assert len(rows) == 2
    assert rows[0]["frm"] == "user@example.com"
    assert rows[0]["subject"].startswith("[dev-watch]")
    assert rows[0]["when"].startswith("Fri, 07 Aug")
    assert rows[1]["frm"] == "홍길동 <hong@example.com>"
    assert assist.parse_mail("메일이 없습니다.") == []
    assert assist.parse_mail("") == []


def test_parse_mail_meta_and_backcompat():
    rows = assist.parse_mail(NEW_RAW)
    assert rows[0]["uid"] == "42" and rows[0]["msgid"] == "<abc@example.com>"
    assert rows[0]["unread"] is True and rows[0]["subject"] == "자료 요청"
    old = "[UID:7] Tue\n  From: a\n  Subject: s\n\n"
    r = assist.parse_mail(old)[0]
    assert r["uid"] == "7" and r["msgid"] == "" and r["unread"] is False


def test_gmail_link_strips_angle_and_quotes():
    url = assist.gmail_link("<abc+x@mail>")
    assert url.startswith("https://mail.google.com/mail/u/0/#search/rfc822msgid")
    assert "<" not in url and ">" not in url


def test_mail_to_issue_dedup():
    form = {"uid": ["42"], "msgid": ["<abc@m>"], "subject": ["자료 요청"],
            "frm": ["김책임 <kim@example.com>"], "when": ["Tue"], "token": ["t"]}
    code, body, loc = assist.handle_mail_to_issue(form)
    assert loc == "/assist"
    code, body, loc = assist.handle_mail_to_issue(form)   # 두 번째
    assert loc == "" and "이미" in body                    # dedup → alert 화면


def test_mail_to_issue_uid_fallback_when_no_msgid():
    form = {"uid": ["7"], "msgid": [""], "subject": ["제목만"], "frm": ["a"],
            "when": [""], "token": ["t"]}
    code, body, loc = assist.handle_mail_to_issue(form)
    assert loc == "/assist"                                # source=mailuid:7
    code, body, loc = assist.handle_mail_to_issue(form)
    assert "이미" in body                                  # mailuid dedup


def test_mail_to_issue_blank_subject_redirects_without_creating():
    """제목 없는 제출은 조용히 302 — 그러나 실제로 아무것도 만들면 안 된다."""
    code, body, loc = assist.handle_mail_to_issue(
        {"uid": ["1"], "msgid": [""], "subject": [""], "frm": ["a"],
         "when": ["x"], "token": ["t"]})
    assert loc == "/assist"
    conn = tracker.connect()
    assert tracker.by_source_prefix(conn, "mail") == {}
    conn.close()


def test_mail_to_issue_no_identifier_shows_alert():
    code, body, loc = assist.handle_mail_to_issue(
        {"uid": [""], "msgid": [""], "subject": ["제목"], "frm": ["a"],
         "when": ["x"], "token": ["t"]})
    assert loc == "" and "식별자가 없다" in body


def test_mail_rows_shows_unread_badge_and_add_form_with_hidden_fields():
    rows = [{"uid": "1", "msgid": "", "unread": True, "subject": "제목",
             "frm": "보낸이", "when": "Tue"}]
    html = assist._mail_rows(rows, {}, "TOK")
    assert '<span class="as-unread">안 읽음</span>' in html and "pill" not in html   # 알약 대신 꼬리 낱말(이슈 #2308 판단 7)
    assert 'action="/assist/mail-to-issue"' in html and "이슈로 만들기" in html
    for name in ("uid", "msgid", "subject", "frm", "when", "token"):
        assert f'name="{name}"' in html


def test_mail_rows_registered_source_links_to_issue_not_form():
    """등록됐으면(srcs 에 걸리면) ➕ 폼 대신 #N 링크 — 두 번 등록 유혹을 없앤다."""
    rows = [{"uid": "1", "msgid": "<a@b>", "unread": False, "subject": "제목",
             "frm": "보낸이", "when": "Tue"}]
    html = assist._mail_rows(rows, {"mail:<a@b>": 5}, "TOK")
    assert 'href="/issues/5">#5</a>' in html
    assert "/assist/mail-to-issue" not in html


def test_mail_fragment_swaps_to_issue_link_after_registration(monkeypatch):
    """등록 전엔 ➕ 폼, handle_mail_to_issue 뒤엔 같은 행이 #N 링크로 바뀐다 —
    **rows 는 캐시돼도 srcs 는 렌더 시점마다 조회한다**는 계약. 두 번째 렌더는
    캐시에서 오므로(fetch 1회), 캐시가 HTML 을 담았다면 여기서 빨갛다."""
    calls = []
    row = {"uid": "42", "msgid": "<abc@m>", "unread": False,
           "subject": "자료 요청", "frm": "김책임", "when": "Tue"}

    def fetch():
        calls.append(1)
        return [row]
    monkeypatch.setattr(assist, "fetch_recent_mail", fetch)
    before = assist.render_mail_fragment("TOK")
    assert 'action="/assist/mail-to-issue"' in before
    assist.handle_mail_to_issue({"uid": ["42"], "msgid": ["<abc@m>"],
                                 "subject": ["자료 요청"], "frm": ["김책임"],
                                 "when": ["Tue"], "token": ["TOK"]})
    after = assist.render_mail_fragment("TOK")
    assert len(calls) == 1                               # rows 는 캐시에서
    assert 'action="/assist/mail-to-issue"' not in after
    assert re.search(r'href="/issues/\d+">#\d+</a>', after)


def test_mail_fragment_header_shows_unread_count(monkeypatch):
    """spec: 메일 카드 헤더는 "📬 최근 메일(안 읽음 N)" — 총 건수 pill 만으론
    안 읽은 게 몇 통인지 알려면 목록을 다 세야 한다(2R finding 3,
    spec-deviation repair). 섞인 unread 값(3건 중 2건 안읽음)으로 카운트가
    맞는지 확인 — 전부 읽음/전부 안읽음이면 우연히 맞을 수 있는 셈이라 안 된다."""
    rows = [
        {"uid": "1", "msgid": "", "unread": True, "subject": "a", "frm": "x", "when": "Tue"},
        {"uid": "2", "msgid": "", "unread": False, "subject": "b", "frm": "y", "when": "Tue"},
        {"uid": "3", "msgid": "", "unread": True, "subject": "c", "frm": "z", "when": "Tue"},
    ]
    monkeypatch.setattr(assist, "fetch_recent_mail", lambda: rows)
    html = assist.render_mail_fragment("TOK")
    assert "최근 메일(안 읽음 2)" in html
    assert '<span class="pill idle">3</span>' in html   # 기존 총 건수 pill 유지


def test_mail_fragment_header_zero_unread_when_all_read(monkeypatch):
    """전부 읽음이면 N=0 — 카운트가 그냥 총 건수를 복사하는 게 아님을 확인."""
    rows = [{"uid": "1", "msgid": "", "unread": False, "subject": "a",
             "frm": "x", "when": "Tue"}]
    monkeypatch.setattr(assist, "fetch_recent_mail", lambda: rows)
    html = assist.render_mail_fragment("TOK")
    assert "최근 메일(안 읽음 0)" in html


def test_mail_rows_subject_links_to_detail():
    """제목만으로 이슈 등록 판단이 안 되는 메일(2026-08-14 실사용) — 제목이
    본문 상세로 가는 링크여야 한다. uid 가 숫자가 아니면 링크를 안 그린다."""
    rows = [{"uid": "42", "msgid": "", "unread": False, "subject": "판단 필요",
             "frm": "x", "when": "Tue"},
            {"uid": "", "msgid": "", "unread": False, "subject": "링크 없음",
             "frm": "y", "when": "Tue"}]
    html = assist._mail_rows(rows, {}, "TOK")
    assert '<a href="/assist/mail/42">판단 필요</a>' in html
    # uid 없는 행: 제목이 링크 없이 바로 온다(눌러도 404 될 링크는 고장으로 읽힌다)
    assert '<div class="rp-t">링크 없음' in html
    assert 'href="/assist/mail/"' not in html


def test_memo_roundtrip_and_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(assist, "MEMO_PATH", str(tmp_path / "memo.md"))
    assert assist.read_memo() == ""          # 부재 = 빈 문자열
    assist.save_memo("첫 메모\n둘째 줄")
    assert assist.read_memo() == "첫 메모\n둘째 줄"
    assist.save_memo("덮어쓰기")
    assert assist.read_memo() == "덮어쓰기"
    assert not list(tmp_path.glob("*.tmp"))  # tmp 잔재 없음(rename 완료)


def test_page_renders_placeholders_and_memo_box_points_at_inbox(monkeypatch):
    """페이지는 골격만 — 일정·메일은 fragment 자리. fetch 가 죽어 있어도
    페이지가 뜬다(동기 시절 '안 열릴 때도 있음' 회귀 방지).

    메모 상자는 이슈 #354 에서 `/inbox/new` 로 옮겼다(텍스트 메모 = 조각) —
    `/memos` 화면이 흡수·리다이렉트로 접히며 옛 파일 프리필(memo.md)을
    보여줄 곳이 없어져 뺐다. `read_memo`/`save_memo` 자체는
    test_memo_roundtrip_and_missing 이 따로 지킨다."""
    monkeypatch.setattr(assist, "fetch_calendar",
                        lambda: (_ for _ in ()).throw(RuntimeError("gcal 죽음")))
    monkeypatch.setattr(assist, "fetch_recent_mail",
                        lambda: (_ for _ in ()).throw(RuntimeError("imap 죽음")))
    html = assist.render_assist_page("tok")
    assert 'data-frag="/fragment/assist-cal"' in html
    assert 'data-frag="/fragment/assist-mail"' in html
    assert 'action="/inbox/new"' in html              # 메모 폼의 새 행선지
    assert 'name="token"' in html                     # 메모 폼에 토큰 hidden


def test_assist_fresh_page_propagates_to_fragment_paths():
    html = assist.render_assist_page("tok", fresh=True)
    assert 'data-frag="/fragment/assist-cal?fresh=1"' in html
    assert 'data-frag="/fragment/assist-mail?fresh=1"' in html


def test_fragments_escape_all_external_fields(monkeypatch):
    """모든 외부값 필드의 이스케이프를 확인한다 (경우 상태와 돌연변이).

    일정/메일 fragment 성공 → 모든 escape 핀이 작동하는지 검증(페이지 동기
    시절의 핀을 fragment 로 그대로 옮겼다)."""
    # 일정: title<script> + place<i>
    monkeypatch.setattr(assist, "fetch_calendar", lambda: [
        {"when": "2026-08-10 10:00 ~ 11:00", "title": "회의<script>c</script>",
         "place": "장소<i>p</i>", "id": ""}
    ])
    cal = assist.render_cal_fragment("tok")
    assert "<script>c</script>" not in cal
    assert "&lt;script&gt;c&lt;/script&gt;" in cal
    assert "<i>p</i>" not in cal
    assert "&lt;i&gt;p&lt;/i&gt;" in cal

    # 메일: subject<script> + frm<script> — uid·msgid·unread 없는 구형 행 dict도
    # 그대로 들어온다(다른 호출처 호환, issues.issue_rows 와 같은 관례).
    monkeypatch.setattr(assist, "fetch_recent_mail", lambda: [
        {"when": "Fri", "frm": "악당 <script>f</script>",
         "subject": "제목<script>x</script>"}
    ])
    mail = assist.render_mail_fragment("tok")
    assert "<script>f</script>" not in mail
    assert "&lt;script&gt;f&lt;/script&gt;" in mail
    assert "<script>x</script>" not in mail
    assert "&lt;script&gt;x&lt;/script&gt;" in mail



def test_build_event_argv_minimal():
    argv = assist.build_event_argv({"title": ["점심 약속"],
                                    "start": ["2026-08-20 12:00"]})
    assert argv[1:3] == ["gcal.py", "create"]
    assert "--title" in argv and "점심 약속" in argv
    assert "--start" in argv and "2026-08-20 12:00" in argv
    assert "--allday" not in argv
    assert "--end" not in argv


def test_build_event_argv_full():
    argv = assist.build_event_argv({"title": ["워크샵"], "start": ["2026-08-20"],
                                    "end": ["2026-08-21"], "location": ["본사"],
                                    "allday": ["1"]})
    assert "--allday" in argv
    assert "--end" in argv and "2026-08-21" in argv
    assert "--location" in argv and "본사" in argv


def test_build_event_argv_requires_title_and_start():
    assert assist.build_event_argv({"title": [""], "start": ["2026-08-20"]}) is None
    assert assist.build_event_argv({"title": ["x"], "start": ["  "]}) is None
    assert assist.build_event_argv({}) is None


def test_event_argv_keeps_shell_metachars_as_one_arg():
    """argv 원소라 셸에 닿지 않는다 — subprocess.run(shell=False) 계약의 단일 지점."""
    argv = assist.build_event_argv({"title": ["a; rm -rf ~"],
                                    "start": ["2026-08-20 12:00"]})
    assert "a; rm -rf ~" in argv


def test_handle_event_reports_failure_visibly(monkeypatch):
    """조용히 302 하면 '만들었다'로 읽힌다 — 구글에 안 들어갔으면 그렇게 말해야 한다."""
    def boom(argv):
        raise RuntimeError("토큰 만료")
    monkeypatch.setattr(assist, "_run", boom)
    code, body, loc = assist.handle_event({"title": ["x"],
                                           "start": ["2026-08-20 12:00"]})
    assert loc == ""
    assert "토큰 만료" in body and '<span class="msr" aria-hidden="true">warning</span>' in body


def test_handle_event_redirects_on_success(monkeypatch):
    monkeypatch.setattr(assist, "_run", lambda argv: "일정 생성 완료: x")
    code, _body, loc = assist.handle_event({"title": ["x"],
                                            "start": ["2026-08-20 12:00"]})
    assert (code, loc) == (200, "/assist")


def test_parse_calendar_picks_up_id():
    """--with-id 는 '    id: <eventId>' 줄을 붙인다 — 삭제 대상 지목용."""
    raw = ("  [2026-08-20 12:00 ~ 13:00] 점심\n"
           "    장소: 회사\n"
           "    id: abc123\n"
           "  [2026-08-21 (종일)] 워크샵\n"
           "    id: def456\n")
    rows = assist.parse_calendar(raw)
    assert [r["id"] for r in rows] == ["abc123", "def456"]
    assert rows[0]["place"] == "회사"


def test_parse_calendar_without_id_stays_blank():
    """id 없는 옛 출력도 그대로 읽혀야 한다(키는 있고 값만 빈다)."""
    rows = assist.parse_calendar("  [2026-08-20 12:00 ~ 13:00] 점심\n")
    assert rows[0]["id"] == ""


def test_fetch_calendar_asks_for_ids(monkeypatch):
    seen = {}
    monkeypatch.setattr(assist, "_run",
                        lambda argv: seen.setdefault("argv", argv) and "" or "")
    assist.fetch_calendar()
    assert "--with-id" in seen["argv"]


def test_fetch_calendar_asks_for_three_days(monkeypatch):
    """비서 일정 카드의 창은 오늘·내일·모레 3 달력일이다(`fetch_calendar` docstring) — 옛 오늘 화면의 시험이
    재던 `--days 3` 을 그 화면이 걷힌 뒤에도 한 곳에서 고정한다."""
    seen = {}
    monkeypatch.setattr(assist, "_run", lambda argv: seen.setdefault("argv", argv) and "" or "")
    assist.fetch_calendar()
    argv = seen["argv"]
    assert argv[argv.index("--days") + 1] == "3"



def test_build_delete_argv_requires_yes_flag():
    """--yes 를 안 붙이면 gcal 이 dry-run 이라 아무것도 안 지운다 — 웹에서 누른
    삭제가 조용히 무동작이 된다."""
    argv = assist.build_event_delete_argv({"id": ["abc123"]})
    assert argv[1:3] == ["gcal.py", "delete"]
    assert "--id" in argv and "abc123" in argv
    assert "--yes" in argv


def test_build_delete_argv_rejects_blank_id():
    assert assist.build_event_delete_argv({"id": [""]}) is None
    assert assist.build_event_delete_argv({}) is None


def test_handle_event_delete_reports_failure(monkeypatch):
    def boom(argv):
        raise RuntimeError("없는 일정입니다")
    monkeypatch.setattr(assist, "_run", boom)
    _code, body, loc = assist.handle_event_delete({"id": ["x"]})
    assert loc == ""
    assert "없는 일정입니다" in body and '<span class="msr" aria-hidden="true">warning</span>' in body


def _outside_acts(html):
    """숨은 동작 묶음(`.rp-acts`)·덧줄(`.rp-info`)을 짝 맞는 `</div>` 까지 뗀 나머지 — 사람에게 보이는 행 몸.
    정규식 최소 일치로 떼면 묶음 뒤에 새어 나온 폼까지 함께 지워 그물이 헛돈다(리뷰 I2 M3) — `<div` 깊이를 센다."""
    import re
    out, i = [], 0
    for m in re.finditer(r'<div class="rp-(?:acts|info)" hidden>', html):
        if m.start() < i:
            continue
        out.append(html[i:m.start()])
        depth, j = 0, m.start()
        for t in re.finditer(r"<(/?)div\b[^>]*>", html[m.start():]):
            depth += -1 if t.group(1) else 1
            if depth == 0:
                j = m.start() + t.end()
                break
        i = j
    out.append(html[i:])
    return "".join(out)


def test_assist_rows_show_no_buttons_or_forms_outside_hidden_acts():
    """비서 일정·메일 행 몸에는 단추·폼이 없다(이슈 #2308 판단 4) — 지우기·이슈로 만들기 폼은 숨은 묶음 안에만 있다."""
    import datetime
    cal = assist._calendar_rows_with_delete(
        [{"when": "2026-08-20 12:00 ~ 13:00", "title": "점심", "place": "", "id": "e1"},
         {"when": "2026-08-20 종일", "title": "휴가", "place": "", "id": ""}], "TOK", today=datetime.date(2026, 8, 20))
    mail = assist._mail_rows([{"uid": "9", "msgid": "<n@x>", "unread": True, "subject": "s", "frm": "a", "when": ""},
                              {"uid": "", "msgid": "", "unread": False, "subject": "t", "frm": "b", "when": ""}], {}, "TOK")
    for html in (cal, mail):
        body = _outside_acts(html)
        assert "<button" not in body and "<form" not in body and "<input" not in body, body
        assert body.count('aria-controls="rp-panel" aria-expanded="false"') == 2
    assert "/assist/event/delete" in cal and "/assist/mail-to-issue" in mail       # 동작은 숨은 묶음 안에 있다


def test_calendar_delete_is_a_panel_line_with_one_confirm():
    """판단 6(이슈 #2308) — 아이콘만 있는 빨간 단추를 없애고 판 줄 「일정 지우기」(`delete_outline`, `--danger` 표식) + 확인
    한 번(첫 누름에 글이 바뀌고 두 번째에 보낸다 — `data-rp-confirm`). 행 몸에는 단추·폼이 없다. 「달력에서 열기」는 그날 일 보기."""
    import datetime
    rows = [{"when": "2026-08-20 12:00 ~ 13:00", "title": "점심", "place": "본사", "id": "abc123"}]
    html = assist._calendar_rows_with_delete(rows, "TOK", today=datetime.date(2026, 8, 18))
    body = _outside_acts(html)
    assert "<button" not in body and "<form" not in body and "btn sm danger" not in html
    acts = html[html.index('class="rp-acts" hidden'):]
    form = acts[acts.index("<form"):acts.index("</form>")]
    assert 'action="/assist/event/delete"' in form and 'value="abc123"' in form and 'value="TOK"' in form
    assert "data-rp-danger" in form and f'data-rp-confirm="{assist.CAL_DELETE_CONFIRM}"' in form
    assert "delete_outline" in form and "일정 지우기" in form and "onsubmit" not in form   # 브라우저 confirm 창은 두지 않는다
    assert 'href="/plan?view=day&off=2"' in acts and "달력에서 열기" in acts
    assert "data-rp-primary" not in html                     # 지우기는 주 동작이 아니다 — 채운 단추 없음
    assert '<div class="rp-tail">2026-08-20 12:00 ~ 13:00 · 본사</div>' in html


def test_mail_rows_primary_is_make_issue_and_linked_rows_open_it():
    """메일 행 — 「+」 단추가 판의 주 단추 「이슈로 만들기」가 됐다. 등록된 메일은 꼬리에 `#N`, 주 단추는 「이슈 #N 열기」."""
    rows = [{"uid": "9", "msgid": "<n@x>", "unread": False, "subject": "제목", "frm": "a", "when": ""}]
    html = assist._mail_rows(rows, {}, "TOK")
    body = _outside_acts(html)
    assert "<button" not in body and "<form" not in body and '<a href="/assist/mail/9">제목</a>' in body
    pri = html[html.index("data-rp-primary"):]
    assert html.count("data-rp-primary") == 1 and 'action="/assist/mail-to-issue"' in pri and "이슈로 만들기" in pri
    linked = assist._mail_rows(rows, {"mail:<n@x>": 12}, "TOK")
    assert '<a href="/issues/12">#12</a></div>' in linked and "이슈 #12 열기" in linked
    assert linked.count("data-rp-primary") == 1 and "mail-to-issue" not in linked


def test_mail_row_tap_opens_the_mail_never_makes_an_issue():
    """폰 누름은 도착지(이슈 #20169) — 주 동작이 「이슈로 만들기」 폼이면 누름은 「메일 열기」다. 등록된 메일은 주 동작 「이슈 #N 열기」로."""
    import helpers
    rows = [{"uid": "9", "msgid": "<n@x>", "unread": False, "subject": "제목", "frm": "a", "when": ""}]
    html = assist._mail_rows(rows, {}, "TOK")
    assert helpers.tap_dest(html) == "/assist/mail/9" and helpers.go_marks(html) == 1
    form = html[html.index('action="/assist/mail-to-issue"'):]
    assert "data-rp-go" not in form[:form.index("</form>")]
    linked = assist._mail_rows(rows, {"mail:<n@x>": 12}, "TOK")
    assert helpers.tap_dest(linked) == "/issues/12" and helpers.go_marks(linked) == 0


def test_calendar_row_tap_opens_the_day_never_deletes():
    import datetime
    import helpers
    rows = [{"when": "2026-08-20 12:00 ~ 13:00", "title": "점심", "place": "", "id": "abc123"}]
    html = assist._calendar_rows_with_delete(rows, "TOK", today=datetime.date(2026, 8, 18))
    assert helpers.tap_dest(html) == "/plan?view=day&off=2" and helpers.go_marks(html) == 1
    form = html[html.index("<form"):html.index("</form>")]
    assert "data-rp-go" not in form


def test_calendar_row_without_id_has_no_delete_button():
    """id 를 못 받은 행에 버튼을 그리면 눌러도 아무 일이 안 난다."""
    rows = [{"when": "x", "title": "y", "place": "", "id": ""}]
    html = assist._calendar_rows_with_delete(rows, "TOK")
    assert "/assist/event/delete" not in html


# ---- gcal 호출 계약(리뷰 C-1) ----
# gcal 이 대상 명시 없는 쓰기를 거부하게 되면서(공유 캘린더 오염 방지) 이
# 호출부 둘이 조용히 죽었다. 단위 테스트 2081건이 전부 초록인 채로 통과했다 —
# 결함이 사는 층이 호출부라서다. 그 층을 재는 그물을 여기 둔다.

def test_event_create_argv_targets_primary_explicitly():
    argv = assist.build_event_argv(
        {"title": ["회의"], "date": ["2026-08-25"], "time_start": ["14:00"]})
    assert "--cal" in argv and argv[argv.index("--cal") + 1] == "primary"
    assert "--allow-primary" in argv, \
        "gcal 은 primary 쓰기에 명시 승인을 요구한다 — 없으면 종료코드 2"


def test_event_delete_argv_targets_primary_explicitly():
    argv = assist.build_event_delete_argv({"id": ["E1"]})
    assert "--cal" in argv and argv[argv.index("--cal") + 1] == "primary"
    assert "--allow-primary" in argv


def test_mail_date_header_becomes_console_time():
    """메일 `Date:` 헤더 원문(`Fri, 18 Sep 2026 09:28:49 +0900`)이 그대로 떴다
    (이슈 #695 C) — 다른 화면과 같은 `ui.ts` 표기로, 못 읽으면 원문."""
    out = assist._mail_ts("Fri, 18 Sep 2026 09:28:49 +0900")
    assert 'class="ts"' in out and "Fri," not in out and "+0900" not in out
    assert assist._mail_ts("garbage") == "garbage"
    assert assist._mail_ts("") == ""
    import inspect
    src = inspect.getsource(assist.render_mail_body_fragment)
    assert '_mail_ts(m["date"])' in src and 'ui.esc(m["date"])' not in src


def test_mail_row_offers_the_customer_record_only_when_recognised():
    """비서의 메일 줄 「가온물산 기록 보기」(이슈 #20796) — 알아본 메일에만 서고, 이름표가 비면 어디에도 없다."""
    rows = [{"uid": "1", "msgid": "<a@b>", "thread": "t1", "subject": "Re: 가온물산 단말 목록", "frm": "배 과장", "when": ""},
            {"uid": "2", "msgid": "<c@d>", "thread": "t2", "subject": "주차 안내", "frm": "배 과장", "when": ""}]
    conn = tracker.connect()
    try:
        assert "기록 보기" not in assist._mail_rows(rows, {}, "TOK", customer_doors.book(conn))
        cid = customer.save(conn, 0, "가온물산", [])
        names = customer_doors.book(conn)
        html = assist._mail_rows(rows, {}, "TOK", names)
        assert html.count("기록 보기") == 1 and f'href="/customers/{cid}"' in html and "가온물산 기록 보기" in html
        left_out = [dict(rows[0], uid="3", thread="t3", subject="Re: [회의록] 가온물산 단말 회의"),
                    dict(rows[0], uid="4", thread="t4", subject="초대: 가온물산 점검 @ 수 오후 2시")]
        assert "기록 보기" not in assist._mail_rows(left_out, {}, "TOK", names)      # 고객 화면이 안 싣는 메일
        customer.fix(conn, "mail", "t1", 0)                 # 사람이 뺀 대화는 알아본 것이 아니다
        assert "기록 보기" not in assist._mail_rows(rows, {}, "TOK", customer_doors.book(conn))
    finally:
        conn.close()
