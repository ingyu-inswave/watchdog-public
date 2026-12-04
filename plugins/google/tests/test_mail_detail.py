"""메일 본문 상세(/assist/mail/<uid> + /fragment/mail-body) — 제목만으로 이슈
등록 판단이 안 되던 실사용 구멍(2026-08-14)의 그물. 본문은 외부인이 쓴 값이라
esc 가 방어선이고, HTML 메일은 렌더가 아니라 태그 제거다."""
import os
import sys

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다
import assist
import tracker

READ_RAW = """From: 김책임 <kim@example.com>
To: 나 <me@example.com>
Date: Thu, 14 Aug 2026 09:00:00 +0900
Subject: 자료 요청
Message-ID: <abc@mail.x>
------------------------------------------------------------
본문 첫 줄
둘째 줄"""


def test_parse_read_roundtrip():
    m = assist.parse_read(READ_RAW)
    assert m["frm"] == "김책임 <kim@example.com>"
    assert m["subject"] == "자료 요청"
    assert m["msgid"] == "<abc@mail.x>"
    assert m["body"] == "본문 첫 줄\n둘째 줄"


def test_parse_read_failure_text_raises():
    """cmd_read 는 못 찾아도 rc 0 으로 실패 문구만 낸다 — 구분선 부재를 실패로
    올려야 카드가 '(본문 없음)'이 아니라 실패를 그린다."""
    try:
        assist.parse_read("메일을 찾을 수 없습니다: UID 99")
    except RuntimeError as e:
        assert "찾을 수 없습니다" in str(e)
    else:
        raise AssertionError("실패 문구가 예외로 오르지 않았다")


def test_strip_html_removes_script_content_and_unescapes():
    out = assist.strip_html(
        "<style>.a{}</style><script>evil()</script>"
        "<p>안내&nbsp;사항</p><div>둘째&amp;셋째</div>")
    assert "evil" not in out and ".a{}" not in out
    assert "안내 사항" in out
    assert "둘째&셋째" in out


def test_detail_page_is_shell_with_fragment():
    html = assist.render_mail_detail_page("42")
    assert 'data-frag="/fragment/mail-body?uid=42"' in html
    assert 'href="/assist"' in html          # 목록으로 돌아가는 길


def test_body_fragment_escapes_and_offers_register(monkeypatch):
    monkeypatch.setattr(assist, "fetch_mail_read", lambda uid: {
        "frm": "김책임", "to": "", "date": "Thu, 14 Aug",
        "subject": "자료<script>s</script>", "msgid": "<abc@m>",
        "body": "본문<script>b</script>"})
    frag = assist.render_mail_body_fragment("TOK", "42")
    assert "<script>s</script>" not in frag and "<script>b</script>" not in frag
    assert "&lt;script&gt;b&lt;/script&gt;" in frag
    assert 'action="/assist/mail-to-issue"' in frag       # 등록 폼
    for name in ("uid", "msgid", "subject", "frm", "when", "token"):
        assert f'name="{name}"' in frag
    assert "rfc822msgid" in frag                          # Gmail 원문 딥링크


def test_body_fragment_html_mail_stripped_with_note(monkeypatch):
    monkeypatch.setattr(assist, "fetch_mail_read", lambda uid: {
        "frm": "a", "to": "", "date": "d", "subject": "s", "msgid": "",
        "body": "[HTML]\n<div><b>강조</b> 내용</div>"})
    frag = assist.render_mail_body_fragment("TOK", "1")
    assert "HTML 메일" in frag
    assert "<b>강조</b>" not in frag
    assert "강조" in frag and "내용" in frag


def test_body_fragment_registered_mail_links_issue(monkeypatch):
    """이미 담긴 메일이면 ➕ 폼 대신 #N — 목록 카드와 같은 계약(msgid 로 담았든
    uid 구형식으로 담았든 둘 다 걸린다)."""
    monkeypatch.setattr(assist, "fetch_mail_read", lambda uid: {
        "frm": "a", "to": "", "date": "d", "subject": "제목",
        "msgid": "<abc@m>", "body": "b"})
    assist.handle_mail_to_issue({"uid": ["42"], "msgid": ["<abc@m>"],
                                 "subject": ["제목"], "frm": ["a"],
                                 "when": ["d"], "token": ["t"]})
    frag = assist.render_mail_body_fragment("TOK", "42")
    assert 'action="/assist/mail-to-issue"' not in frag
    assert "#1" in frag and 'href="/issues/1"' in frag


def test_body_fragment_invalidates_mail_caches(monkeypatch):
    """본문 조회는 곧 Gmail 읽음 처리(cmd_read 가 PEEK 아님) — 메일 캐시를 안
    비우면 방금 읽은 메일이 TTL 동안 '안읽음' 알약·건수로 남는다(리뷰
    Important 3). 실패(fetch 예외) 시엔 읽음 처리도 없었으니 캐시를 남긴다."""
    import cache
    cache.save(assist.MAIL_RECENT_FRAG, [{"m": 1}])
    cache.save(assist.MAIL_UNREAD_FRAG, [{"m": 1}])
    monkeypatch.setattr(assist, "fetch_mail_read", lambda uid: {
        "frm": "a", "to": "", "date": "d", "subject": "s", "msgid": "",
        "body": "b"})
    assist.render_mail_body_fragment("TOK", "1")
    assert cache.load(assist.MAIL_RECENT_FRAG) is None
    assert cache.load(assist.MAIL_UNREAD_FRAG) is None

    cache.save(assist.MAIL_RECENT_FRAG, [{"m": 2}])
    monkeypatch.setattr(assist, "fetch_mail_read",
                        lambda uid: (_ for _ in ()).throw(RuntimeError("죽음")))
    try:
        assist.render_mail_body_fragment("TOK", "1")
    except RuntimeError:
        pass
    assert cache.load(assist.MAIL_RECENT_FRAG) is not None


def test_body_fragment_registered_by_uid_only(monkeypatch):
    monkeypatch.setattr(assist, "fetch_mail_read", lambda uid: {
        "frm": "a", "to": "", "date": "d", "subject": "제목",
        "msgid": "", "body": "b"})
    conn = tracker.connect()
    tracker.create(conn, "제목", source="mailuid:7", size="M")
    conn.close()
    frag = assist.render_mail_body_fragment("TOK", "7")
    assert 'href="/issues/1"' in frag


def test_parse_read_splits_attachment_section_off_body():
    """read 는 본문 뒤에 `=`*60 + 첨부 절을 붙인다(이슈 #1461) — 카드 본문에
    「첨부 없음」이 섞이지 않게 갈라 attachments 로 둔다."""
    raw = READ_RAW + "\n" + "=" * 60 + "\n첨부 1개:\n  [1] a.xml · 5.0KB · text/xml\n"
    m = assist.parse_read(raw)
    assert m["body"] == "본문 첫 줄\n둘째 줄"
    assert m["attachments"] == ["첨부 1개:", "[1] a.xml · 5.0KB · text/xml"]
    m = assist.parse_read(READ_RAW + "\n" + "=" * 60 + "\n첨부 없음")
    assert m["body"] == "본문 첫 줄\n둘째 줄" and m["attachments"] == ["첨부 없음"]
    assert assist.parse_read(READ_RAW)["attachments"] == []
