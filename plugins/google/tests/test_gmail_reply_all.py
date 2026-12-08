"""gmail.py reply 의 받는 사람(이슈 #20079) — 기본은 전체 회신이라 원본 받는 사람·참조가 빠지지 않는다.
#20077 회신 초안이 원본 참조 5명을 잃은 자리의 그물. 실제 메일 계정에는 붙지 않는다."""
import email
import email.policy
import email.utils
import os
import sys
from email.header import Header
from email.mime.text import MIMEText

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

ME = "me@example.com"


def _orig(frm, to, cc=None, reply_to=None, refs=None):
    # 실제 메일처럼 이름만 encoded-word 로 — 값을 그대로 넣으면 compat32 가 주소까지 감싼다(#2116)
    enc = gmail.encode_addr_header
    m = MIMEText("x", "plain", "utf-8")
    m["From"] = enc(frm)
    m["To"] = enc(to)
    if cc:
        m["Cc"] = cc if "=?" in cc else enc(cc)
    if reply_to:
        m["Reply-To"] = enc(reply_to)
    m["Message-ID"] = "<b@x>"
    if refs:
        m["References"] = refs
    return email.message_from_bytes(m.as_bytes())


def _addrs(value):
    return [a.lower() for _, a in email.utils.getaddresses([value])] if value else []


def test_reply_all_keeps_cc_and_drops_me():
    # #20077 원본 꼴 그대로 — 이름 뒤 공백 없는 주소와 숫자로 시작하는 그룹 이름이 섞였다
    o = _orig("홍길동 <lee@example.com>", "나 <me@example.com>",
              "김철수 <baek@example.com>, 박영희<kim@example.com>, 0.가나팀 <team@example.com>")
    to, cc = gmail.reply_recipients(o, ME)
    assert _addrs(to) == ["lee@example.com"]
    assert _addrs(cc) == ["baek@example.com", "kim@example.com", "team@example.com"]


def test_other_to_recipients_stay_and_duplicates_collapse():
    o = _orig("A <a@example.com>", "Me <ME@example.com>, B <b@example.com>, A <a@example.com>",
              "C <c@example.com>, B <b@example.com>")
    to, cc = gmail.reply_recipients(o, ME)
    assert _addrs(to) == ["a@example.com", "b@example.com"]
    assert _addrs(cc) == ["c@example.com"]


def test_reply_to_wins_over_from():
    o = _orig("A <a@example.com>", ME, reply_to="List <list@example.com>")
    to, cc = gmail.reply_recipients(o, ME)
    assert _addrs(to) == ["list@example.com"] and cc == ""


def test_reply_to_my_own_sent_mail_goes_to_its_recipients():
    o = _orig(f"Me <{ME}>", "X <x@example.com>", "Y <y@example.com>")
    to, cc = gmail.reply_recipients(o, ME)
    assert _addrs(to) == ["x@example.com"] and _addrs(cc) == ["y@example.com"]


def test_sender_only_is_old_shape():
    o = _orig("A <a@example.com>", f"{ME}, B <b@example.com>", "C <c@example.com>")
    assert gmail.reply_recipients(o, ME, sender_only=True) == ("A <a@example.com>", "")


def test_encoded_name_with_comma_does_not_split_address():
    name = Header("김, 철수", "utf-8").encode()
    o = _orig("A <a@example.com>", ME, f"{name} <kc@example.com>")
    to, cc = gmail.reply_recipients(o, ME)
    assert [(gmail.decode_mime_header(n), a) for n, a in email.utils.getaddresses([cc])] == [("김, 철수", "kc@example.com")]
    # 메시지 헤더로 넣고 다시 읽어도 짝이 그대로다
    msg = MIMEText("x", "plain", "utf-8")
    msg["Cc"] = gmail.encode_addr_header(cc)
    back = email.message_from_bytes(msg.as_bytes(), policy=email.policy.default)
    assert [(a.display_name, a.addr_spec) for a in back["Cc"].addresses] == [("김, 철수", "kc@example.com")]


class _FakeImap:
    def __init__(self, raw):
        self.raw = raw

    def select(self, *_a):
        return "OK", [b"1"]

    def fetch(self, *_a):
        return "OK", [(b"1", self.raw)]

    def logout(self):
        pass


def test_cmd_reply_draft_carries_cc_and_references(monkeypatch):
    o = _orig("홍길동 <lee@example.com>", f"나 <{ME}>", "김철수 <baek@example.com>", refs="<a@x>")
    saved = {}
    monkeypatch.setattr(gmail, "load_config", lambda: {"email": ME})
    monkeypatch.setattr(gmail, "connect_imap", lambda _c: _FakeImap(o.as_bytes()))
    monkeypatch.setattr(gmail, "_save_draft_cli", lambda _c, msg, _a: saved.setdefault("msg", msg))

    class A:
        uid, body, draft, family, keep_old, sender_only = "1", "본문", True, None, False, False
    gmail.cmd_reply(A)
    msg = email.message_from_bytes(saved["msg"].as_bytes(), policy=email.policy.default)
    assert [a.addr_spec for a in msg["To"].addresses] == ["lee@example.com"]
    assert [(a.display_name, a.addr_spec) for a in msg["Cc"].addresses] == [("김철수", "baek@example.com")]
    assert str(msg["References"]).split() == ["<a@x>", "<b@x>"]
