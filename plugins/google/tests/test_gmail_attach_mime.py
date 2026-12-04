"""gmail.py send --attach 의 첨부 MIME 형식 — 확장자로 정한다.

모든 첨부를 application/octet-stream 으로 붙이면 받는 쪽(Gmail 웹 포함)이 PNG 를 그림으로
보이지 않는다(2026-12-04 견본 메일 실측: 인라인은 image/png, 같은 파일의 첨부는 octet-stream).
모르는 확장자만 octet-stream 으로 남긴다."""
import email
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "gapi"))
import gmail

CONFIG = {"email": "me@example.com"}
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _attachments(tmp_path, names, **kw):
    paths = []
    for n in names:
        p = tmp_path / n
        p.write_bytes(PNG if n.endswith(".png") else b"{}")
        paths.append(str(p))
    msg = gmail.build_message(CONFIG, "", "제목", "본문", attachments=paths, **kw)
    parsed = email.message_from_bytes(msg.as_bytes())
    return {part.get_filename(): part for part in parsed.walk()
            if part.get_content_disposition() == "attachment"}


def test_png_attachment_is_image_png(tmp_path):
    got = _attachments(tmp_path, ["sync-flow.png"])
    part = got["sync-flow.png"]
    assert part.get_content_type() == "image/png"
    assert part.get_payload(decode=True) == PNG


def test_known_types_follow_extension(tmp_path):
    got = _attachments(tmp_path, ["a.json", "b.zip", "c.jpg"])
    assert got["a.json"].get_content_type() == "application/json"
    assert got["b.zip"].get_content_type() == "application/zip"
    assert got["c.jpg"].get_content_type() == "image/jpeg"


def test_unknown_extension_stays_octet_stream(tmp_path):
    got = _attachments(tmp_path, ["raw.unknownext"])
    assert got["raw.unknownext"].get_content_type() == "application/octet-stream"


def test_content_type_carries_name_for_old_clients(tmp_path):
    got = _attachments(tmp_path, ["그림.png"])
    part = got["그림.png"]
    assert part.get_param("name") is not None


def test_inline_and_attachment_together(tmp_path):
    img = tmp_path / "x.png"
    img.write_bytes(PNG)
    got = _attachments(tmp_path, ["x.png"], html="<img src='cid:x'>",
                       inline_images=[("x", str(img))])
    assert got["x.png"].get_content_type() == "image/png"
