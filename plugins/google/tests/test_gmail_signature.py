"""gmail.py 서명(이슈 #20174) — send·reply 가 사이트 설정의 서명을 본문 끝에 한 번만 붙인다.

서명 글은 `[plugins.google] mail_signature` 에만 있다(공개본에 이름을 두지 않는다). HTML 본문에도 붙고,
본문 끝에 이미 있으면 건너뛰며, `--no-signature` 로 한 번 뺀다. 설정을 못 읽으면 보내지 않는다."""
import email
import os
import sys

import pytest

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

CONFIG = {"email": "me@example.com"}
SIG = "--\n홍길동\n예시회사 예시팀"
BODY = "안녕하세요.\n예시팀 홍길동입니다.\n\n\n본문.\n\n\n감사합니다.\n"


def _parts(msg):
    parsed = email.message_from_bytes(msg.as_bytes())
    return {p.get_content_type(): p.get_payload(decode=True).decode()
            for p in parsed.walk() if not p.is_multipart()}


def test_plain_gets_signature_after_blank_line():
    out = _parts(gmail.build_message(CONFIG, "a@example.com", "제목", BODY, signature=SIG))["text/plain"]
    assert out.endswith("감사합니다.\n\n--\n홍길동\n예시회사 예시팀\n")


def test_no_signature_when_empty():
    out = _parts(gmail.build_message(CONFIG, "a@example.com", "제목", BODY))["text/plain"]
    assert out == BODY


def test_not_added_twice():
    once = gmail.add_signature(BODY, SIG)
    assert gmail.add_signature(once, SIG) == once
    # 구분 줄 뒤 공백(`-- `)·끝 빈 줄이 달라도 같은 서명으로 본다
    assert gmail.add_signature(once.replace("--\n", "-- \n") + "\n\n", SIG).count("홍길동\n예시회사") == 1


def test_fragment_in_greeting_does_not_count():
    # 여는 말의 소속 소개는 서명이 아니다 — 끝에서만 본다
    body = "안녕하세요.\n예시회사 예시팀\n\n\n본문.\n"
    assert gmail.add_signature(body, "예시회사 예시팀").endswith("본문.\n\n예시회사 예시팀\n")


def test_html_gets_signature_before_body_close():
    msg = gmail.build_message(CONFIG, "a@example.com", "제목", BODY,
                              html="<html><body><p>본문 &amp; 끝</p></body></html>", signature=SIG)
    parts = _parts(msg)
    html = parts["text/html"]
    assert html.index("홍길동") < html.index("</body>")
    assert "예시회사 예시팀" in html and html.count("홍길동") == 1
    assert parts["text/plain"].rstrip().endswith("예시회사 예시팀")


def test_html_escapes_and_skips_existing():
    sig = "--\nA <b> & C"
    once = gmail.add_signature_html("<p>x</p>", sig)
    assert "A &lt;b&gt; &amp; C" in once and once.startswith("<p>x</p>")
    assert gmail.add_signature_html(once, sig) == once


def _site(tmp_path, monkeypatch, text):
    p = tmp_path / "site.toml"
    p.write_text(text, encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))


def test_load_signature_from_site(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, '[plugins.google]\nmail_signature = """--\n홍길동\n예시회사"""\n')
    assert gmail.load_signature() == ("--\n홍길동\n예시회사", "")


def test_load_signature_absent_is_empty(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "[me]\nname = 'x'\n")
    assert gmail.load_signature() == ("", "")


def test_broken_site_stops_send(tmp_path, monkeypatch, capsys):
    _site(tmp_path, monkeypatch, "[plugins.google\nmail_signature = 1\n")
    with pytest.raises(SystemExit) as e:
        gmail._signature_or_exit()
    assert e.value.code == 1
    assert "--no-signature" in capsys.readouterr().err


def _run_send(monkeypatch, argv):
    sent = []
    monkeypatch.setattr(gmail, "load_config", lambda: CONFIG)
    monkeypatch.setattr(gmail, "_save_draft_cli", lambda config, msg, args: sent.append(msg))
    monkeypatch.setattr(sys, "argv", ["gmail.py", "send", "--draft", "--subject", "제목", "--body", BODY] + argv)
    gmail.main()
    return _parts(sent[0])["text/plain"]


def test_send_cli_uses_site_signature_and_no_signature_flag(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, '[plugins.google]\nmail_signature = "--\\n홍길동"\n')
    assert _run_send(monkeypatch, []).endswith("감사합니다.\n\n--\n홍길동\n")
    assert _run_send(monkeypatch, ["--no-signature"]) == BODY


class _Imap:
    def __init__(self, raw):
        self.raw = raw

    def select(self, *_):
        return "OK", []

    def fetch(self, *_):
        return "OK", [(b"1", self.raw)]

    def logout(self):
        pass


def test_reply_cli_appends_signature(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, '[plugins.google]\nmail_signature = "--\\n홍길동"\n')
    raw = b"From: a@example.com\r\nTo: me@example.com\r\nSubject: hi\r\nMessage-ID: <1@x>\r\n\r\nbody\r\n"
    sent = []
    monkeypatch.setattr(gmail, "load_config", lambda: CONFIG)
    monkeypatch.setattr(gmail, "connect_imap", lambda config: _Imap(raw))
    monkeypatch.setattr(gmail, "_save_draft_cli", lambda config, msg, args: sent.append(msg))
    monkeypatch.setattr(sys, "argv", ["gmail.py", "reply", "1", "--draft", "--body", "답장 본문.\n"])
    gmail.main()
    assert _parts(sent[0])["text/plain"] == "답장 본문.\n\n--\n홍길동\n"


SIG_HTML = '<div dir="ltr" class="gmail_signature"><table><tr><td><b>홍길동</b> &amp; 팀</td></tr></table></div>'


def test_plain_body_gets_html_alternative_with_gmail_signature():
    # HTML 서명이 있으면 평문 메일에도 HTML 대체본을 만들어 로고·표 서명을 싣는다 — 본문은 줄 그대로 감싼다
    msg = gmail.build_message(CONFIG, "a@example.com", "제목", BODY + "<태그>\n", signature=SIG, signature_html=SIG_HTML)
    parts = _parts(msg)
    assert parts["text/plain"].endswith("<태그>\n\n--\n홍길동\n예시회사 예시팀\n")
    html = parts["text/html"]
    assert "white-space:pre-wrap" in html and "&lt;태그&gt;" in html
    assert html.index("감사합니다.") < html.index(SIG_HTML)
    assert html.count("gmail_signature") == 1


def test_html_body_gets_gmail_block_once():
    out = gmail.add_signature_html("<html><body><p>x</p></body></html>", SIG, SIG_HTML)
    assert out.index(SIG_HTML) < out.index("</body>")
    assert gmail.add_signature_html(out, SIG, SIG_HTML) == out


def test_html_already_signed_in_gmail_web_skips():
    signed = "<p>x</p>" + SIG_HTML
    assert gmail.add_signature_html(signed, SIG, SIG_HTML) == signed


def test_load_signature_html(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "[plugins.google]\nmail_signature = \"--\\n홍길동\"\nmail_signature_html = \'\'\'<b>홍길동</b>\'\'\'\n")
    assert gmail.load_signature() == ("--\n홍길동", "<b>홍길동</b>")


def test_send_cli_plain_with_html_signature(tmp_path, monkeypatch):
    _site(tmp_path, monkeypatch, "[plugins.google]\nmail_signature = \"--\\n홍길동\"\nmail_signature_html = '<b>홍길동</b>'\n")
    sent = []
    monkeypatch.setattr(gmail, "load_config", lambda: CONFIG)
    monkeypatch.setattr(gmail, "_save_draft_cli", lambda config, msg, args: sent.append(msg))
    monkeypatch.setattr(sys, "argv", ["gmail.py", "send", "--draft", "--subject", "제목", "--body", BODY])
    gmail.main()
    parts = _parts(sent[0])
    assert parts["text/plain"].endswith("--\n홍길동\n") and "<b>홍길동</b>" in parts["text/html"]


def test_plain_already_signed_gets_html_block_instead():
    # 본문에 평문 서명을 이미 썼어도 HTML 대체본에는 평문 서명 대신 Gmail 서명 블록이 한 번 선다
    signed = gmail.add_signature(BODY, SIG)
    parts = _parts(gmail.build_message(CONFIG, "a@example.com", "제목", signed, signature=SIG, signature_html=SIG_HTML))
    assert parts["text/plain"] == signed
    html = parts["text/html"]
    assert html.count("gmail_signature") == 1 and "예시회사 예시팀" not in html and "감사합니다." in html


def test_strip_signature():
    signed = gmail.add_signature(BODY, SIG)
    assert gmail.strip_signature(signed, SIG) == BODY.rstrip("\n") + "\n"
    assert gmail.strip_signature(BODY, SIG) == BODY
