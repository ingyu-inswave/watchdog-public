"""gmail.py 첨부 목록·저장(이슈 #1461) — read 가 본문만 찍어 209KB 첨부를 세션이
놓친 구멍의 그물. 가짜 MIME 메시지로 분류·저장·경로 조작 방어·목록 첨부 수를
잰다. 실제 메일 계정에는 붙지 않는다."""
import hashlib
import os
import sys
from email.header import Header
from email.mime.application import MIMEApplication
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.message import EmailMessage

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 100
XML = b"<?xml version='1.0'?><root>" + b"x" * 5000 + b"</root>"


def build_mail(attach_name="W-DeviceMgr_Remote_Ver7.xml", with_inline=True):
    """Gmail 이 보내는 꼴: related(본문 alternative + 서명 로고 inline) + 첨부."""
    root = MIMEMultipart("mixed")
    root["Subject"] = "Re: 로그 전달"
    related = MIMEMultipart("related")
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText("본문입니다", "plain", "utf-8"))
    alt.attach(MIMEText("<p>본문입니다</p>", "html", "utf-8"))
    related.attach(alt)
    if with_inline:
        img = MIMEImage(PNG, "png")
        img.add_header("Content-ID", "<ii_logo1>")
        img.add_header("Content-Disposition", "inline", filename="image001.png")
        related.attach(img)
    root.attach(related)
    if attach_name:
        att = MIMEApplication(XML, "xml")
        att.replace_header("Content-Type", "text/xml")
        att.add_header("Content-Disposition", "attachment", filename=attach_name)
        root.attach(att)
    return root


def test_attachment_and_inline_are_separated():
    att, inl = gmail.collect_parts(build_mail())
    assert [a["name"] for a in att] == ["W-DeviceMgr_Remote_Ver7.xml"]
    assert att[0]["size"] == len(XML)
    assert att[0]["ctype"] == "text/xml"
    assert [a["cid"] for a in inl] == ["ii_logo1"]


def test_format_lists_attachment_line_and_inline_separately():
    att, inl = gmail.collect_parts(build_mail())
    text = gmail.format_parts(att, inl)
    assert text.splitlines()[0] == "=" * 60
    assert "첨부 1개:" in text
    assert "  [1] W-DeviceMgr_Remote_Ver7.xml · 4.9KB · text/xml" in text
    assert "인라인 이미지 1개" in text and "cid:ii_logo1" in text


def test_no_attachment_says_so_explicitly():
    """비어 있는 것과 안 본 것을 가른다 — 첨부 없으면 「첨부 없음」 한 줄."""
    att, inl = gmail.collect_parts(build_mail(attach_name=None, with_inline=False))
    assert att == [] and inl == []
    assert gmail.format_parts(att, inl) == "=" * 60 + "\n첨부 없음"
    plain = MIMEText("단일 파트", "plain", "utf-8")
    assert gmail.collect_parts(plain) == ([], [])


def test_encoded_korean_filename_is_decoded():
    """RFC 2047 인코딩어(=?UTF-8?B?…?=) 파일명 — 한글 첨부명이 깨져 보이지 않아야."""
    root = MIMEMultipart("mixed")
    root.attach(MIMEText("본문", "plain", "utf-8"))
    att = MIMEApplication(b"abc", "pdf")
    att.add_header("Content-Disposition", "attachment",
                   filename=Header("오류 로그.pdf", "utf-8").encode())
    root.attach(att)
    got, _ = gmail.collect_parts(root)
    assert got[0]["name"] == "오류 로그.pdf"


def test_rfc2231_filename_is_decoded():
    msg = EmailMessage()
    msg.set_content("본문")
    msg.add_attachment(b"abc", maintype="application", subtype="octet-stream",
                       filename="결과 보고.zip")       # email 패키지가 filename*= 로 쓴다
    got, _ = gmail.collect_parts(msg)
    assert got[0]["name"] == "결과 보고.zip"


def test_attached_mail_counts_as_one_attachment():
    """첨부된 메일(message/rfc822) 안으로 내려가면 그 메일의 본문·첨부가 섞인다."""
    inner = build_mail()
    root = MIMEMultipart("mixed")
    root.attach(MIMEText("전달합니다", "plain", "utf-8"))
    from email.mime.message import MIMEMessage
    fwd = MIMEMessage(inner)
    fwd.add_header("Content-Disposition", "attachment", filename="원본.eml")
    root.attach(fwd)
    got, inl = gmail.collect_parts(root)
    assert [a["ctype"] for a in got] == ["message/rfc822"]
    assert inl == []
    assert got[0]["size"] > 0


def test_safe_filename_blocks_path_traversal():
    assert gmail.safe_filename("../../etc/passwd", 1) == "passwd"
    assert gmail.safe_filename("C:\\Users\\x\\evil.bat", 1) == "evil.bat"
    assert gmail.safe_filename("/abs/a.txt", 1) == "a.txt"
    assert gmail.safe_filename("..", 3) == "attachment-3"
    assert gmail.safe_filename("", 2) == "attachment-2"
    assert gmail.safe_filename(".bashrc", 1) == "bashrc"
    assert gmail.safe_filename("a\nb.txt", 1) == "a_b.txt"


def test_save_writes_bytes_and_never_overwrites(tmp_path):
    att, _ = gmail.collect_parts(build_mail())
    lines = []
    first = gmail.save_attachments(att, str(tmp_path), out=lines.append)
    second = gmail.save_attachments(att, str(tmp_path), out=lines.append)
    p1, p2 = first[0][0], second[0][0]
    assert os.path.basename(p1) == "W-DeviceMgr_Remote_Ver7.xml"
    assert os.path.basename(p2) == "W-DeviceMgr_Remote_Ver7 (2).xml"
    for p in (p1, p2):
        assert hashlib.sha256(open(p, "rb").read()).hexdigest() == \
            hashlib.sha256(XML).hexdigest()
    assert lines[0] == f"저장: {p1} · 4.9KB"


def test_save_traversal_name_stays_inside_folder(tmp_path):
    att, _ = gmail.collect_parts(build_mail(attach_name="../../escape.xml"))
    dest = tmp_path / "out"
    saved = gmail.save_attachments(att, str(dest), out=lambda s: None)
    assert os.path.dirname(saved[0][0]) == str(dest)
    assert not (tmp_path / "escape.xml").exists()


def test_save_does_not_follow_dangling_symlink(tmp_path):
    """같은 이름의 (깨진) 심링크가 있으면 그걸 따라가 쓰지 않고 새 이름을 쓴다."""
    target = tmp_path / "elsewhere.txt"
    (tmp_path / "W-DeviceMgr_Remote_Ver7.xml").symlink_to(target)
    att, _ = gmail.collect_parts(build_mail())
    saved = gmail.save_attachments(att, str(tmp_path), out=lambda s: None)
    assert os.path.basename(saved[0][0]) == "W-DeviceMgr_Remote_Ver7 (2).xml"
    assert not target.exists()


def test_save_with_no_attachment_says_so(tmp_path):
    lines = []
    att, _ = gmail.collect_parts(build_mail(attach_name=None))
    assert gmail.save_attachments(att, str(tmp_path), out=lines.append) == []
    assert lines == ["저장할 첨부가 없습니다."]


# ── 목록 첨부 수(BODYSTRUCTURE) ─────────────────────────────────────────

BS1 = (b'12804 (BODYSTRUCTURE ((("TEXT" "PLAIN" ("CHARSET" "UTF-8") NIL NIL "BASE64" 10 1 NIL NIL NIL)'
       b' "ALTERNATIVE") ("TEXT" "XML" ("NAME" "a.xml") "<f_1>" NIL "BASE64" 9 1 NIL'
       b' ("ATTACHMENT" ("FILENAME" "a.xml")) NIL) ("IMAGE" "PNG" NIL "<ii_1>" NIL "BASE64" 9 NIL'
       b' ("INLINE" ("FILENAME" "image001.png")) NIL) "MIXED"))')
BS2 = b'12803 (BODYSTRUCTURE ("TEXT" "PLAIN" ("CHARSET" "UTF-8") NIL NIL "7BIT" 5 1 NIL NIL NIL))'


class FakeImap:
    def __init__(self, data, status="OK"):
        self.data, self.status = data, status

    def fetch(self, ids, items):
        assert items == "(BODYSTRUCTURE)"
        return self.status, self.data


def test_list_counts_only_attachment_dispositions():
    got = gmail._fetch_attach_counts(FakeImap([BS1, BS2]), [b"12804", b"12803"])
    assert got == {12804: 1, 12803: 0}


def test_list_counts_survive_literal_split():
    """BODYSTRUCTURE 안 리터럴({n})이면 imaplib 이 튜플로 쪼갠다 — 이어 붙여 센다."""
    data = [(b'7 (BODYSTRUCTURE (("TEXT" "PLAIN" NIL NIL NIL "7BIT" 1 1 NIL NIL NIL)'
             b' ("APPLICATION" "PDF" ("NAME" {5}', b'a"b.p'),
            b') NIL NIL "BASE64" 3 NIL ("attachment" ("FILENAME" "x.pdf")) NIL) "MIXED"))',
            BS2]
    assert gmail._fetch_attach_counts(FakeImap(data), [b"7", b"12803"]) == {7: 1, 12803: 0}


def test_list_counts_failure_is_empty_not_exception():
    assert gmail._fetch_attach_counts(FakeImap([], status="NO"), [b"1"]) == {}

    class Boom:
        def fetch(self, *a):
            raise OSError("끊김")
    assert gmail._fetch_attach_counts(Boom(), [b"1"]) == {}
